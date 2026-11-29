# Starlette 앱: 모든 요청에 Host·쿠키 토큰을, WebSocket에 Origin을 확인하고 라우트를 붙인다.
import asyncio
import hmac
import json
from datetime import datetime, timezone
from pathlib import Path

from starlette.applications import Starlette
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from starlette.routing import Mount, Route, WebSocketRoute
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocketDisconnect

from mah_console import params
from mah_console.board import board, etag, task_text
from mah_console.usage import load_gate, summarize

COOKIE = "mah_console"
STATIC = Path(__file__).resolve().parent.parent / "static"


class Guard:
    """ASGI 미들웨어: Host·토큰(·WS Origin)이 맞지 않으면 라우트에 닿기 전에 거부한다."""

    def __init__(self, app, token, port):
        self.app, self.token = app, token
        self.host = f"127.0.0.1:{port}"
        self.origin = f"http://{self.host}"

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        h = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope["headers"]}
        cookie = _cookie(h.get("cookie", ""), COOKIE)
        ok_token = hmac.compare_digest(cookie, self.token)
        if scope["type"] == "websocket":
            if h.get("host") != self.host or h.get("origin") != self.origin or not ok_token:
                return await send({"type": "websocket.close", "code": 4403})
            return await self.app(scope, receive, send)
        if h.get("host") != self.host:
            return await PlainTextResponse("forbidden host", 403)(scope, receive, send)
        if ok_token:
            return await self.app(scope, receive, send)
        q = dict(p.split("=", 1) for p in scope["query_string"].decode().split("&") if "=" in p)
        if scope["path"] == "/" and hmac.compare_digest(q.get("t", ""), self.token):
            r = RedirectResponse("/", 303)
            r.set_cookie(COOKIE, self.token, httponly=True, samesite="strict", path="/")
            return await r(scope, receive, send)
        return await PlainTextResponse("unauthorized", 401)(scope, receive, send)


def _cookie(header, name):
    for part in header.split(";"):
        k, _, v = part.strip().partition("=")
        if k == name:
            return v
    return ""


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


def build_app(harness, token, port, tabs, shell, auto=None, check=None):
    """tabs: 프로젝트 탭(Tabs), shell: 전역 PowerShell 콘솔, auto: 예약 시작(AutoStart, 없으면 None),
    check: 하네스 설정 검증(harness → 오류 문장|None, 없으면 파라미터 저장 불가)."""
    tasks = Path(harness) / "tasks"
    handlers = {}

    def tab_handler(tid):
        if tid not in handlers:
            handlers[tid] = console_endpoint(lambda: tabs.get(tid), start=lambda force: tabs.start(tid, force=force),
                                             status=lambda: {"running": tabs.running(), "limit": tabs.limit()})
        return handlers[tid]
    tabs.on_replace = lambda tid: tid in handlers and handlers[tid].kick()

    async def index(request):
        return FileResponse(STATIC / "index.html")

    async def usage(request):
        try:
            gate = load_gate(harness)
        except RuntimeError as e:
            return JSONResponse({"error": str(e)}, 500)
        return JSONResponse(summarize(Path(harness) / "_shared" / "usage.json", datetime.now(timezone.utc), gate))

    async def tab_list(request):
        counts = (await asyncio.to_thread(board, tasks, None, datetime.now(), set()))["counts"]
        a = request.app.state.auto
        empty = {"progress": 0, "queue": 0}
        return JSONResponse({"tabs": [{**t, **counts.get(t["project"], empty)} for t in tabs.list()],
                             "projects": sorted(counts), "running": tabs.running(), "limit": tabs.limit(),
                             "autostart": a.enabled if a else None, "autostart_error": a.last_error if a else None})

    async def tab_add(request):
        body = await _json_body(request)
        project = body.get("project") if body else None
        if not isinstance(project, str) or not 0 < len(project.strip()) <= 60:
            return JSONResponse({"error": "project는 1~60자"}, 400)
        return JSONResponse({"id": tabs.add(project.strip())})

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

    async def tab_ws(ws):
        await tab_handler(ws.path_params["tid"])(ws)

    app = Starlette(routes=[Route("/", index), Route("/api/usage", usage),
                            Route("/api/tabs", tab_list), Route("/api/tabs", tab_add, methods=["POST"]),
                            Route("/api/tabs/{tid}", tab_close, methods=["DELETE"]),
                            Route("/api/board", board_view), Route("/api/task/{name}", task_view),
                            Route("/api/autostart", autostart, methods=["POST"]),
                            Route("/api/params", params_view), Route("/api/params", params_save, methods=["POST"]),
                            Mount("/static", StaticFiles(directory=STATIC)),
                            WebSocketRoute("/ws/console/pwsh", console_endpoint(lambda: shell)),
                            WebSocketRoute("/ws/console/tab/{tid}", tab_ws)])
    app.state.auto = auto
    return Guard(app, token, port)
