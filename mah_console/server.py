# Starlette 앱: 모든 요청에 Host를, API·WS에 헤더 토큰과 Origin을 확인하고 라우트를 붙인다.
import asyncio
import hmac
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs

from starlette.applications import Starlette
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from starlette.routing import Mount, Route, WebSocketRoute
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocketDisconnect


class NoCacheStatic(StaticFiles):
    """매번 ETag로 최신 여부를 확인하게 한다 — 헤더가 없으면 Chrome이 일반 새로고침(F5)에서 옛 app.js를 그대로 써 수정이 화면에 안 보인다."""
    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response

from mah_console import assign, feed, history, local as local_mod, params, rules, stream, waits
from mah_console.history import HOSTS
from mah_console.board import board, etag, task_dir, task_text
from mah_console.tabs import ANY
from mah_console.usage import load_gate, summarize

HEADER = "x-mah-token"
STATIC = Path(__file__).resolve().parent.parent / "static"


class Guard:
    """ASGI 미들웨어: Host·토큰(·Origin)이 맞지 않으면 라우트에 닿기 전에 거부한다.
    토큰은 쿠키가 아니라 헤더(x-mah-token)로 받는다. 쿠키는 포트를 가리지 않고 같은 호스트의 다른 서비스에도
    실려 가기 때문이다(레드팀 r1 #2). 브라우저는 WS에 헤더를 못 붙이므로 WS만 쿼리 t도 받는다.
    화면(/)과 정적 파일은 비밀이 없어 토큰 없이 준다. 상태를 바꾸는 요청은 Origin도 같아야 한다(#4)."""

    def __init__(self, app, token, port):
        self.app, self.token = app, token.encode()
        self.host = f"127.0.0.1:{port}"
        self.origin = f"http://{self.host}"

    def _ok(self, given):
        return bool(given) and hmac.compare_digest(given.encode("utf-8", "surrogateescape"), self.token)

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        h = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope["headers"]}
        if scope["type"] == "websocket":
            q = parse_qs(scope["query_string"].decode("latin-1"))
            given = h.get(HEADER) or (q.get("t") or [""])[0]
            if h.get("host") != self.host or h.get("origin") != self.origin or not self._ok(given):
                return await send({"type": "websocket.close", "code": 4403})
            return await self.app(scope, receive, send)
        if h.get("host") != self.host:
            return await PlainTextResponse("forbidden host", 403)(scope, receive, send)
        path, method = scope["path"], scope["method"]
        if method in ("GET", "HEAD") and (path == "/" or path.startswith("/static/")):
            return await self.app(scope, receive, send)
        if not self._ok(h.get(HEADER, "")):
            return await PlainTextResponse("unauthorized", 401)(scope, receive, send)
        if method not in ("GET", "HEAD") and h.get("origin") != self.origin:
            return await PlainTextResponse("forbidden origin", 403)(scope, receive, send)
        return await self.app(scope, receive, send)


def console_endpoint(get, start=None, status=None):
    """콘솔 하나의 WS 엔드포인트. get() → Console(없으면 None, 연결 거부).
    연결은 하나만 둔다. 새 연결이 오면 이전 연결을 닫고, 버퍼부터 보낸 뒤 실시간 출력을 잇는다.
    start(force)가 없으면 아직 시작 안 한 세션을 첫 연결 때 시작한다(PowerShell).
    있으면 시작하지 않고 status()를 idle로 알린 뒤 화면의 {"type":"start"}를 기다린다(탭 콘솔, P1-D3·D4)."""
    current = {"ws": None, "push": None}
    replaced, reopen = object(), object()  # 이전 연결에 보내는 신호: 자기 루프에서 스스로 닫는다

    async def endpoint(ws):
        console = get()
        if console is None:
            return await ws.close(4404)
        await ws.accept()
        loop, q = asyncio.get_running_loop(), asyncio.Queue()
        def push(item):  # 리더 스레드에서도 부른다. 연결이 끝나 루프가 닫혔으면 버린다
            try:
                loop.call_soon_threadsafe(q.put_nowait, item)
            except RuntimeError:
                pass
        if current["push"] is not None:
            current["push"](replaced)
        current.update(ws=ws, push=push)
        if console.pid is None and start is None:
            await asyncio.to_thread(console.start)
        console.on_exit = lambda code: push({"type": "exit", "code": code})
        await ws.send_bytes(console.attach(push))
        if console.pid is None:
            push({"type": "idle", **status()})
        elif not console.alive and console.exit_code is not None:
            push({"type": "exit", "code": console.exit_code})

        async def sender():
            while True:
                item = await q.get()
                if item is replaced:
                    return await ws.close(4000)
                if item is reopen:
                    return await ws.close(4001)  # 콘솔이 새 프로세스로 바뀜(예약 시작) → 화면이 다시 붙는다
                await (ws.send_text(json.dumps(item)) if isinstance(item, dict) else ws.send_bytes(item))

        task = asyncio.create_task(sender())
        try:
            while True:
                m = await ws.receive()
                if m["type"] == "websocket.disconnect":
                    break
                if m.get("bytes"):
                    console.write(m["bytes"].decode("utf-8", "replace"))
                elif m.get("text"):
                    ctl = json.loads(m["text"])
                    if ctl.get("type") == "resize":
                        console.resize(int(ctl["cols"]), int(ctl["rows"]))
                    elif ctl.get("type") == "restart":
                        await asyncio.to_thread(console.restart)
                    elif ctl.get("type") == "start" and start is not None and console.pid is None:
                        ok = await asyncio.to_thread(start, bool(ctl.get("force")))
                        push({"type": "started"} if ok else {"type": "idle", **status()})
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            task.cancel()
            if current["ws"] is ws:
                current.update(ws=None, push=None)
                console.attach(None)

    endpoint.kick = lambda: current["push"] and current["push"](reopen)
    return endpoint


def console_route(console, path="/ws/console"):
    return WebSocketRoute(path, console_endpoint(lambda: console))


def create_app(token, port, routes=()):
    return Guard(Starlette(routes=list(routes)), token, port)


async def _json_body(request):
    try:
        body = await request.json()
    except ValueError:
        return None
    return body if isinstance(body, dict) else None


def build_app(harness, token, port, tabs, shell, auto=None, check=None, adopter=None, assign_check=None, refresh=None,
              feed_dir=None, local=None, git_repos=None, projects=None):
    """tabs: 프로젝트 탭(Tabs), shell: 전역 PowerShell 콘솔, auto: 예약 시작(AutoStart, 없으면 None),
    check: 하네스 설정 검증(harness → 오류 문장|None, 없으면 파라미터 저장 불가)."""
    tasks = Path(harness) / "tasks"
    git_file = Path(git_repos) if git_repos else Path(os.environ.get("LOCALAPPDATA", Path.home())) / "mah-console" / "git_repos.json"
    handlers = {}

    def tab_handler(tid):
        if tid not in handlers:
            handlers[tid] = console_endpoint(lambda: tabs.get(tid), start=lambda force: tabs.start(tid, force=force),
                                             status=lambda: {"running": tabs.running(), "limit": tabs.limit()})
        return handlers[tid]
    tabs.on_replace = lambda tid: tid in handlers and handlers[tid].kick()

    async def index(request):
        return FileResponse(STATIC / "index.html")

    refreshing = set()

    async def usage(request):
        try:
            gate = load_gate(harness)
        except RuntimeError as e:
            return JSONResponse({"error": str(e)}, 500)
        path, now = Path(harness) / "_shared" / "usage.json", datetime.now(timezone.utc)
        # 하네스 필요 시 갱신(예약 작업 대체): 화면을 보는 동안만, 기다리지 않고 뒤에서. 끝나면 다음 요청에 반영된다
        if not refreshing and os.environ.get("MAH_USAGE_REFRESH") != "0" and hasattr(gate, "refresh"):
            t = asyncio.create_task(asyncio.to_thread(gate.refresh, path, ["claude", "codex", "gemini"], now))
            refreshing.add(t); t.add_done_callback(refreshing.discard)
        out = summarize(path, now, gate)
        if local is not None:  # P5-D7: 상단 Local 막대
            try:
                out.append(await asyncio.to_thread(local.summary))
            except Exception:
                pass
        return JSONResponse(out)

    forcing = set()

    async def usage_refresh(request):  # "지금 갱신": 새 값이어도 세 벤더 수집기를 돌리고 끝나면 돌려준다(20초 남짓)
        if forcing:
            return JSONResponse({"error": "이미 갱신 중"}, 409)
        try:
            gate = load_gate(harness)
        except RuntimeError as e:
            return JSONResponse({"error": str(e)}, 500)
        forcing.add(1)
        try:
            await asyncio.to_thread(gate.refresh, Path(harness) / "_shared" / "usage.json", ["claude", "codex", "gemini"],
                                    datetime.now(timezone.utc), force=True)
        finally:
            forcing.clear()
        return JSONResponse({"ok": True})

    async def local_view(request):  # P5
        if local is None:
            return JSONResponse({"error": "로컬 LLM 관리 꺼짐"}, 503)
        return JSONResponse(await asyncio.to_thread(local.state))

    async def local_act(request):  # P5-D3·D6·D8: 시작은 뒤에서, 중지는 P5가 띄운 서버만
        body = await _json_body(request)
        if local is None:
            return JSONResponse({"error": "로컬 LLM 관리 꺼짐"}, 503)
        act = request.path_params["act"]
        try:
            if act == "start" and body and isinstance(body.get("model"), str):
                await asyncio.to_thread(local.start, body["model"], body.get("port"))
            elif act == "stop" and body:
                await asyncio.to_thread(local.stop, body.get("port"))
            else:
                return JSONResponse({"error": "start{model,port} 또는 stop{port}"}, 400)
        except local_mod.Invalid as e:
            return JSONResponse({"error": str(e)}, 400)
        except local_mod.Busy as e:
            return JSONResponse({"error": str(e)}, 409)
        return JSONResponse({"ok": True})

    async def tab_list(request):
        counts = (await asyncio.to_thread(board, tasks, None, datetime.now(), set()))["counts"]
        a = request.app.state.auto
        empty = {"progress": 0, "queue": 0}
        now = datetime.now()
        wait = lambda t: {"wait": waits.state(tabs.consoles.get(t["id"]), t.get("host", "claude"), now)}  # P8-D3
        return JSONResponse({"tabs": [{**t, **counts.get(t["project"], empty), **wait(t)} for t in tabs.list()],
                             "running": tabs.running(), "limit": tabs.limit(), "default_host": assign.orchestrator_host(),
                             "autostart": a.enabled if a else None, "autostart_error": a.last_error if a else None})

    async def tab_add(request):
        body = await _json_body(request)
        project = body.get("project") if body else None
        if not isinstance(project, str) or not 0 < len(project.strip()) <= 60:
            return JSONResponse({"error": "project는 1~60자"}, 400)
        place = body.get("place", "harness")
        if place not in ("harness", "project"):
            return JSONResponse({"error": "place는 harness 또는 project"}, 400)
        host = body.get("host", "claude")
        if host not in HOSTS:
            return JSONResponse({"error": "host는 " + "·".join(HOSTS)}, 400)
        cwd = None
        if place == "project":  # P1-D10: 🌳 탭과 같은 판정. 못 찾으면 🧭
            try:
                cwd = (await asyncio.to_thread(_git_repo, project.strip()))["path"]
            except (LookupError, OSError):
                cwd = None
        return JSONResponse({"id": tabs.add(project.strip(), cwd, host)})

    async def tab_close(request):
        await asyncio.to_thread(tabs.close, request.path_params["tid"])
        return JSONResponse({"ok": True})

    async def board_view(request):
        tag = await asyncio.to_thread(etag, tasks)
        if request.headers.get("if-none-match") == tag:
            return Response(status_code=304, headers={"etag": tag})
        data = await asyncio.to_thread(board, tasks, request.query_params.get("project", ""), datetime.now())
        return JSONResponse(data, headers={"etag": tag})

    async def task_view(request):
        got = task_text(tasks, request.path_params["name"])
        return JSONResponse(got) if got else JSONResponse({"error": "없음"}, 404)

    async def stream_view(request):  # P4-D2: 패널이 열려 있는 동안 화면이 2초마다 새 줄만 받아 간다
        d = task_dir(tasks, request.path_params["name"])
        if d is None:
            return JSONResponse({"error": "없음"}, 404)
        try:
            since = json.loads(request.query_params.get("since") or "{}")
        except ValueError:
            since = None
        got = await asyncio.to_thread(stream.read, d, since)
        return JSONResponse(got) if got is not None else JSONResponse({"error": "since 형식 오류"}, 400)

    async def autostart(request):
        body = await _json_body(request)
        a = request.app.state.auto
        if a is None or not body or not isinstance(body.get("enabled"), bool):
            return JSONResponse({"error": "enabled(bool) 필요"}, 400)
        a.enabled = body["enabled"]
        return JSONResponse({"enabled": a.enabled})

    async def params_view(request):
        return JSONResponse(await asyncio.to_thread(params.state, harness))

    async def params_save(request):  # P2-D2·D7
        body = await _json_body(request)
        if check is None:
            return JSONResponse({"error": "하네스 검증기 없음(Git Bash 확인)"}, 503)
        if not body or not isinstance(body.get("values"), dict) or not isinstance(body.get("base_hash"), str):
            return JSONResponse({"error": "values(객체)·base_hash(문자열) 필요"}, 400)
        try:
            return JSONResponse(await asyncio.to_thread(params.save, harness, body["values"], body["base_hash"], check))
        except params.Conflict as e:
            return JSONResponse({"error": str(e)}, 409)
        except params.Invalid as e:
            return JSONResponse({"error": str(e)}, 400)

    async def session_list(request):  # 외부 세션(SE-D1·D2)
        if adopter is None:
            return JSONResponse({"sessions": [], "error": "가져오기 꺼짐"})
        rows = await asyncio.to_thread(adopter.list)
        return JSONResponse({"sessions": rows or [], "auto": adopter.auto,
                             "error": None if rows is not None else "프로세스 목록을 읽을 수 없음"})

    async def session_adopt(request):  # SE-D3·D4: 조건이 맞으면 바로, 아니면 쉬는 순간에
        if adopter is None:
            return JSONResponse({"error": "가져오기 꺼짐"}, 503)
        try:
            pid = int(request.path_params["pid"])
        except ValueError:
            return JSONResponse({"error": "pid는 정수"}, 400)
        return JSONResponse(await asyncio.to_thread(adopter.request, pid))

    async def tab_candidates(request):  # P1-D12: ＋를 열 때만 계산한다(저장소 찾기에 git을 부른다)
        return JSONResponse({"projects": await asyncio.to_thread(_git()[0].candidates, tasks, git_file, projects)})

    async def tab_harness(request):  # P1-D11: 🔌 탭 → 같은 대화로 멀티에이전트(📁) 전환
        if adopter is None:
            return JSONResponse({"error": "가져오기 꺼짐"}, 503)
        return JSONResponse(await asyncio.to_thread(adopter.harness, request.path_params["tid"]))

    def _tab(tid):
        return next((t for t in tabs.list() if t["id"] == tid), None)

    async def tab_history(request):  # P7-D4: 그 탭 폴더의 지난 대화
        t = _tab(request.path_params["tid"])
        if t is None:
            return JSONResponse({"error": "탭 없음"}, 404)
        host = t.get("host", "claude")
        running = await asyncio.to_thread(adopter.live_sessions) if adopter and host == "claude" else set()
        rows = await asyncio.to_thread(history.listing, host, t.get("cwd") or harness, running)
        return JSONResponse({"host": host, "sessions": rows})

    async def tab_resume(request):  # P7-D4: 고른 지난 대화를 이 탭에서 잇는다. 같은 대화를 두 곳에서 잇지 않게 꺼진 탭만
        t = _tab(request.path_params["tid"])
        body = await _json_body(request)
        sid = body.get("id") if body else None
        if t is None:
            return JSONResponse({"error": "탭 없음"}, 404)
        if t["running"]:
            return JSONResponse({"error": "콘솔이 돌고 있음 — 끝낸 뒤 다시"}, 409)
        if tabs.running() >= tabs.limit():
            return JSONResponse({"error": "동시 실행 한도"}, 409)
        host = t.get("host", "claude")
        running = await asyncio.to_thread(adopter.live_sessions) if adopter and host == "claude" else set()
        rows = await asyncio.to_thread(history.listing, host, t.get("cwd") or harness, running)
        if not any(r["id"] == sid for r in rows):  # 목록에 있던 값만 — 콘솔 인자로 간다
            return JSONResponse({"error": "목록에 없는 세션"}, 400)
        await asyncio.to_thread(tabs.resume, t["id"], sid, t.get("cwd") or harness, bool(t.get("plain")))
        return JSONResponse({"state": "resumed", "tab": t["id"]})

    async def tab_host(request):  # P7-D6: 다른 호스트로 넘기기
        body = await _json_body(request)
        host = body.get("host") if body else None
        if host not in HOSTS or adopter is None:
            return JSONResponse({"error": "host는 " + "·".join(HOSTS)}, 400)
        try:
            return JSONResponse(await asyncio.to_thread(adopter.switch_host, request.path_params["tid"], host))
        except OSError as e:  # 그 호스트 실행 파일이 없음
            return JSONResponse({"state": "error", "error": str(e)})

    async def session_auto(request):  # SE-D5: mah 세션 자동 가져오기 스위치
        body = await _json_body(request)
        if adopter is None or not body or not isinstance(body.get("enabled"), bool):
            return JSONResponse({"error": "enabled(bool) 필요"}, 400)
        adopter.auto = body["enabled"]
        return JSONResponse({"enabled": adopter.auto})

    async def assign_view(request):  # P2b
        return JSONResponse(await asyncio.to_thread(assign.state, harness))

    async def assign_save(request):  # P2B-D2: 저장 전 diff는 화면이, 판정은 하네스 검사기가
        body = await _json_body(request)
        if assign_check is None:
            return JSONResponse({"error": "하네스 검사기 없음"}, 503)
        if not body or not isinstance(body.get("base_hash"), str):
            return JSONResponse({"error": "orchestrator·slots·base_hash 필요"}, 400)
        try:
            return JSONResponse(await asyncio.to_thread(assign.save, harness, body, body["base_hash"], assign_check))
        except params.Conflict as e:
            return JSONResponse({"error": str(e)}, 409)
        except params.Invalid as e:
            return JSONResponse({"error": str(e)}, 400)

    async def models_refresh(request):  # P2B-D4: 하네스 수집기를 다시 돌린다
        if refresh is None:
            return JSONResponse({"error": "수집기 없음"}, 503)
        try:
            err = await asyncio.to_thread(refresh, harness)
        except Exception as e:  # 시간 초과 등
            err = str(e)
        if err:
            return JSONResponse({"error": err}, 502)
        return JSONResponse(await asyncio.to_thread(assign.state, harness))

    async def feed_view(request):  # P3-D1·D2: 검토 대기함(해결 안 된 human)·처리 내역(auto)
        tag = await asyncio.to_thread(feed.etag, feed_dir)
        if request.headers.get("if-none-match") == tag:
            return Response(status_code=304, headers={"etag": tag})
        return JSONResponse(await asyncio.to_thread(feed.view, harness, feed_dir), headers={"etag": tag})

    async def feed_act(request):  # P3-D4·D5·D7: 고정 문장을 그 프로젝트 탭 콘솔에 입력만 한다(Enter는 사람이)
        body = await _json_body(request)
        if not body or "button" not in body:
            return JSONResponse({"error": "button 필요"}, 400)
        try:
            project, text = feed.sentence(await asyncio.to_thread(feed.read, feed_dir),
                                          request.path_params["fid"], body["button"])
        except ValueError as e:
            return JSONResponse({"error": str(e)}, 400)
        tid = tabs.find(project, ANY)  # P1-D10: 🧭 탭 먼저, 없으면 📁 탭
        console = tabs.get(tid) if tid else None
        if console is None:
            return JSONResponse({"error": f"'{project}' 탭이 없음 — 탭을 열고 다시 누르세요"}, 409)
        if not console.alive:
            return JSONResponse({"error": f"'{project}' 탭 콘솔이 꺼져 있음 — 시작한 뒤 다시 누르세요", "tab": tid}, 409)
        console.write(text)
        return JSONResponse({"tab": tid, "text": text})

    def _git():  # P6-D2: 🌳 탭을 처음 열 때만 불러온다(그 전에는 메모리를 쓰지 않음)
        from mah_console.git import instruct, ops, safety
        return instruct, ops, safety

    def _git_repo(project):
        instruct, _, _ = _git()
        r = instruct.resolve(project, tasks, git_file, projects)
        if not r["path"]:
            raise LookupError(f"'{project}' 프로젝트의 Git 저장소를 찾지 못함 — 경로를 지정하세요")
        return r

    def _git_read(name, q):
        """🌳 탭 읽기 API. 저장소 경로는 화면이 아니라 서버가 프로젝트 이름으로 정한다(P6-D3)."""
        instruct, ops, safety = _git()
        project = q.get("project", "")
        if name == "repo":
            return instruct.resolve(project, tasks, git_file, projects)
        r = _git_repo(project)
        repo = r["path"]
        if name == "overview":
            wts, br = ops.worktrees(repo), ops.branches(repo)
            for b in br["local"]:
                b["agent_task"] = safety.agent_branch(b["name"])
            return {**r, "worktrees": wts, "branches": br,
                    "remotes": [{**x, "forge": ops.forge(x["url"])} for x in ops.remotes(repo)],
                    "sessions": safety.sessions([w["path"] for w in wts]), "mah_tasks": safety.mah_tasks(repo, tasks)}
        if name == "graph":
            return ops.graph(repo, max(50, min(2000, int(q.get("limit") or 300))))
        if name == "commit":
            return ops.commit_detail(repo, q.get("rev"))
        if name == "diff":
            return ops.file_diff(repo, q.get("rev"), q.get("path"), q.get("base") or None)
        if name == "preview":
            return ops.merge_preview(repo, q.get("target"), q.get("source"))
        if name == "conflict":
            return ops.conflict_file(repo, q.get("tree"), q.get("path"))
        if name == "preflight":
            return safety.preflight(repo, instruct.worktree(repo, q.get("worktree"))["path"], q.get("op"), tasks)
        if name == "reflog":
            return {"rows": ops.reflog(instruct.worktree(repo, q.get("worktree"))["path"])}
        raise LookupError("없는 API")

    def _git_error(e):
        _, ops, _ = _git()
        if isinstance(e, LookupError):
            return JSONResponse({"error": str(e).strip("'\"")}, 404)
        if isinstance(e, (ValueError, ops.GitError)):
            return JSONResponse({"error": str(e)}, 400)
        raise e

    async def git_get(request):
        try:
            return JSONResponse(await asyncio.to_thread(_git_read, request.path_params["name"], request.query_params))
        except Exception as e:
            return _git_error(e)

    async def git_repo_save(request):  # 자동으로 못 찾거나 틀렸을 때 사용자가 지정(P6-D3)
        body = await _json_body(request)
        if not body or not isinstance(body.get("project"), str) or not isinstance(body.get("path", ""), str):
            return JSONResponse({"error": "project·path 필요"}, 400)
        try:
            await asyncio.to_thread(_git()[0].save, git_file, body["project"], body.get("path", ""))
            return JSONResponse(await asyncio.to_thread(_git_read, "repo", {"project": body["project"]}))
        except Exception as e:
            return _git_error(e)

    async def git_instruct(request):  # P6-D4·D5: 검증된 인자로 만든 한 줄 문장을 그 프로젝트 탭 콘솔에 입력만 한다(Enter는 사람)
        body = await _json_body(request)
        if not body or not isinstance(body.get("project"), str):
            return JSONResponse({"error": "project 필요"}, 400)
        project = body["project"]
        tid = tabs.find(project, ANY)  # P1-D10: 🧭 탭 먼저, 없으면 📁 탭
        console = tabs.get(tid) if tid else None
        if console is None:
            return JSONResponse({"error": f"'{project}' 탭이 없음"}, 409)
        if not console.alive:
            return JSONResponse({"error": f"'{project}' 탭 콘솔이 꺼져 있음 — 시작한 뒤 다시 누르세요", "tab": tid}, 409)
        instruct = _git()[0]
        try:
            text, check = await asyncio.to_thread(
                lambda: instruct.sentence(_git_repo(project)["path"], body, tasks))
        except instruct.Refused as e:
            return JSONResponse({"error": str(e), "preflight": e.preflight}, 409)
        except Exception as e:
            return _git_error(e)
        console.write(text)
        return JSONResponse({"tab": tid, "text": text, "preflight": check})

    async def rules_view(request):  # P3-D8: 규칙·권한
        return JSONResponse(await asyncio.to_thread(rules.state, harness))

    async def rules_guard(request):  # guard _extra 추가 편집 — 판정은 하네스 검증기(P2와 같은 절차)
        body = await _json_body(request)
        if check is None:
            return JSONResponse({"error": "하네스 검증기 없음(Git Bash 확인)"}, 503)
        if not body or not isinstance(body.get("base_hash"), str):
            return JSONResponse({"error": "key·values·base_hash 필요"}, 400)
        try:
            return JSONResponse(await asyncio.to_thread(rules.save_extra, harness, body.get("key"), body.get("values"),
                                                        body["base_hash"], check))
        except params.Conflict as e:
            return JSONResponse({"error": str(e)}, 409)
        except params.Invalid as e:
            return JSONResponse({"error": str(e)}, 400)

    async def rules_approvals(request):  # 5b 사전 승인 추가·철회 — 하네스 CLI가 판정(RA-D2·D4)
        body = await _json_body(request)
        if not body:
            return JSONResponse({"error": "본문 필요"}, 400)
        try:
            err = await asyncio.to_thread(rules.approvals, harness, sys.executable, body)
        except params.Invalid as e:
            return JSONResponse({"error": str(e)}, 400)
        except (OSError, subprocess.TimeoutExpired) as e:
            err = f"하네스 CLI 실행 실패: {e}"
        return JSONResponse({"error": err} if err else {"ok": True})

    async def tab_ws(ws):
        await tab_handler(ws.path_params["tid"])(ws)

    app = Starlette(routes=[Route("/", index), Route("/api/usage", usage), Route("/api/usage/refresh", usage_refresh, methods=["POST"]),
                            Route("/api/tabs", tab_list), Route("/api/tabs", tab_add, methods=["POST"]),
                            Route("/api/tabs/candidates", tab_candidates),
                            Route("/api/tabs/{tid}", tab_close, methods=["DELETE"]),
                            Route("/api/tabs/{tid}/harness", tab_harness, methods=["POST"]),
                            Route("/api/tabs/{tid}/history", tab_history),
                            Route("/api/tabs/{tid}/resume", tab_resume, methods=["POST"]),
                            Route("/api/tabs/{tid}/host", tab_host, methods=["POST"]),
                            Route("/api/board", board_view), Route("/api/task/{name}", task_view),
                            Route("/api/stream/{name}", stream_view),
                            Route("/api/local", local_view), Route("/api/local/{act}", local_act, methods=["POST"]),
                            Route("/api/autostart", autostart, methods=["POST"]),
                            Route("/api/params", params_view), Route("/api/params", params_save, methods=["POST"]),
                            Route("/api/assign", assign_view), Route("/api/assign", assign_save, methods=["POST"]),
                            Route("/api/models/refresh", models_refresh, methods=["POST"]),
                            Route("/api/sessions", session_list),
                            Route("/api/rules", rules_view), Route("/api/rules/guard", rules_guard, methods=["POST"]),
                            Route("/api/rules/approvals", rules_approvals, methods=["POST"]),
                            Route("/api/feed", feed_view), Route("/api/feed/{fid}/act", feed_act, methods=["POST"]),
                            Route("/api/git/repo", git_repo_save, methods=["POST"]),
                            Route("/api/git/instruct", git_instruct, methods=["POST"]),
                            Route("/api/git/{name}", git_get),
                            Route("/api/sessions/auto", session_auto, methods=["POST"]),
                            Route("/api/sessions/{pid}/adopt", session_adopt, methods=["POST"]),
                            Mount("/static", NoCacheStatic(directory=STATIC)),
                            WebSocketRoute("/ws/console/pwsh", console_endpoint(lambda: shell)),
                            WebSocketRoute("/ws/console/tab/{tid}", tab_ws)])
    app.state.auto = auto
    return Guard(app, token, port)
