# 탭·보드·작업 원문 API와 탭별 콘솔 WebSocket(P1-D2·D4·D5·D8·D9) 회귀 테스트.
import json

import pytest
from starlette.testclient import TestClient

from mah_console.console import Console
from mah_console.server import HEADER, build_app
from mah_console.tabs import Tabs
from tests.test_ws_console import read_until

TOKEN = "t" * 43
ORIGIN = "http://127.0.0.1:8000"
HDR = {"host": "127.0.0.1:8000", "origin": ORIGIN}


@pytest.fixture
def env(tmp_path):
    h = tmp_path / "harness"
    (h / "tasks" / "job").mkdir(parents=True)
    (h / "tasks" / "job" / "task.md").write_text("status: in_progress\nproject: a\n", encoding="utf-8")
    (h / "tasks" / "job" / "log.md").write_text("[2026-11-29 09:00] [DECISION] 시작\n", encoding="utf-8")
    limit = {"n": 1}
    tabs = Tabs(tmp_path / "tabs.json", lambda prompt=None: Console(["cmd"], cwd="."), lambda: limit["n"], lambda: ["a", "b"])
    c = TestClient(build_app(h, TOKEN, 8000, tabs, Console(["cmd"], cwd=".")), base_url=ORIGIN)
    c.headers[HEADER] = TOKEN
    c.headers["origin"] = ORIGIN  # 브라우저 화면이 보내는 것과 같게(쓰기 요청은 Origin 필요)
    yield c, tabs, limit
    tabs.stop_all()


def test_new_routes_need_auth(env):
    c, _, _ = env
    bare = TestClient(c.app, base_url=ORIGIN)
    for path in ("/api/tabs", "/api/board?project=a", "/api/task/job"):
        assert bare.get(path).status_code == 401, path


def test_tabs_list_add_close(env):
    c, tabs, _ = env
    got = c.get("/api/tabs").json()
    assert [(t["id"], t["project"], t["progress"]) for t in got["tabs"]] == [("t1", "a", 1), ("t2", "b", 0)]
    assert got["running"] == 0 and got["limit"] == 1 and got["autostart"] is None
    assert c.post("/api/tabs", json={"project": "새 것"}).json() == {"id": "t3"}
    for bad in ({}, {"project": ""}, {"project": "x" * 61}, {"project": 3}):
        assert c.post("/api/tabs", json=bad).status_code == 400
    assert c.delete("/api/tabs/t3").status_code == 200
    assert [t["id"] for t in c.get("/api/tabs").json()["tabs"]] == ["t1", "t2"]


def test_board_etag_and_task_text(env):
    c, _, _ = env
    r = c.get("/api/board?project=a")
    assert [x["name"] for x in r.json()["columns"]["progress"]] == ["job"]
    assert c.get("/api/board?project=a", headers={"if-none-match": r.headers["etag"]}).status_code == 304
    assert c.get("/api/task/job").json()["log"].startswith("[2026-11-29 09:00]")
    assert c.get("/api/task/..").status_code == 404 and c.get("/api/task/nope").status_code == 404


def test_stream_api_and_card_line(env, tmp_path):  # P4-D2·D4
    c, _, _ = env
    ev = tmp_path / "harness" / "tasks" / "job" / "artifacts" / "events"
    ev.mkdir(parents=True)
    (tmp_path / "harness" / "tasks" / "job" / "workers" / "local").mkdir(parents=True)
    r0 = c.get("/api/board?project=a")
    (ev / "A-local.jsonl").write_text('{"event": "model", "model": "m"}\n', encoding="utf-8")
    r = c.get("/api/board?project=a", headers={"if-none-match": r0.headers["etag"]})
    assert r.status_code == 200                                   # 이벤트가 붙으면 보드도 바뀐다
    agent = r.json()["columns"]["progress"][0]["agents"][0]
    assert agent["role"] == "local" and agent["last"] == "ℹ 모델 m" and agent["stalled_min"] is None
    got = c.get("/api/stream/job").json()["files"][0]
    assert got["role"] == "local" and got["entries"][0]["s"] == "모델 m"
    since = json.dumps({"A-local.jsonl": got["offset"]})
    assert c.get("/api/stream/job", params={"since": since}).json()["files"][0]["entries"] == []
    assert c.get("/api/stream/..").status_code == 404 and c.get("/api/stream/nope").status_code == 404
    for bad in ('{"../x": 0}', "[1]", "nope"):
        assert c.get("/api/stream/job", params={"since": bad}).status_code == 400, bad
    assert TestClient(c.app, base_url=ORIGIN).get("/api/stream/job").status_code == 401


def test_tab_console_waits_for_start_and_respects_limit(env):
    c, tabs, limit = env
    with c.websocket_connect("/ws/console/tab/t1", headers=HDR) as ws:
        ws.receive_bytes()                                             # 빈 버퍼
        assert json.loads(ws.receive_text()) == {"type": "idle", "running": 0, "limit": 1}
        ws.send_text(json.dumps({"type": "start"}))
        assert json.loads(ws.receive_text()) == {"type": "started"}
        ws.send_bytes(b"echo tab-one\r")
        read_until(ws, b"tab-one")
    with c.websocket_connect("/ws/console/tab/t2", headers=HDR) as ws:
        ws.receive_bytes()
        assert json.loads(ws.receive_text())["type"] == "idle"
        ws.send_text(json.dumps({"type": "start"}))                    # 한도 1이 참 → 거부
        assert json.loads(ws.receive_text()) == {"type": "idle", "running": 1, "limit": 1}
        ws.send_text(json.dumps({"type": "start", "force": True}))     # [그래도 시작]
        assert json.loads(ws.receive_text()) == {"type": "started"}
    assert tabs.running() == 2


def test_unknown_tab_ws_is_closed(env):
    c, _, _ = env
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect):
        with c.websocket_connect("/ws/console/tab/t99", headers=HDR) as ws:
            ws.receive_bytes()


def test_autostart_toggle(env):
    c, _, _ = env

    class Auto:
        enabled, last_error = True, None
    c.app.app.state.auto = auto = Auto()
    assert c.get("/api/tabs").json()["autostart"] is True
    c.post("/api/autostart", json={"enabled": False})
    assert auto.enabled is False and c.get("/api/tabs").json()["autostart"] is False


def test_params_api(tmp_path):
    from tests.test_params import HARNESS
    import shutil
    h = tmp_path / "h"
    shutil.copytree(HARNESS / "_shared", h / "_shared", ignore=shutil.ignore_patterns("__pycache__", "usage.json"))
    (h / "_local").mkdir()
    errs = {"v": None}
    tabs = Tabs(tmp_path / "tabs.json", lambda prompt=None: Console(["cmd"], cwd="."), lambda: 1, lambda: [])
    c = TestClient(build_app(h, TOKEN, 8000, tabs, Console(["cmd"], cwd="."), check=lambda _: errs["v"]), base_url=ORIGIN)
    assert TestClient(c.app, base_url=ORIGIN).get("/api/params").status_code == 401
    c.headers[HEADER] = TOKEN
    st = c.get("/api/params").json()
    assert st["hash"] == "" and "절약" in st["presets"]
    ok = c.post("/api/params", json={"values": {"policy.sessions.max_concurrent": 3}, "base_hash": ""}, headers=HDR)
    assert ok.status_code == 200 and ok.json()["hash"]
    stale = c.post("/api/params", json={"values": {"policy.sessions.max_concurrent": 1}, "base_hash": ""}, headers=HDR)
    assert stale.status_code == 409
    assert c.post("/api/params", json={"values": {"x": 1}, "base_hash": ok.json()["hash"]}, headers=HDR).status_code == 400
    assert c.post("/api/params", json={"values": []}, headers=HDR).status_code == 400
    errs["v"] = "config: 거부"
    bad = c.post("/api/params", json={"values": {"policy.sessions.max_concurrent": 4}, "base_hash": ok.json()["hash"]}, headers=HDR)
    assert bad.status_code == 400 and "거부" in bad.json()["error"]


class FakeAdopter:
    def __init__(self):
        self.asked, self.auto = [], False

    def list(self):
        return [{"pid": 10, "cwd": "D:\p", "status": "idle", "project": "p", "tasks": [], "workers": [], "waiting": False}]

    def request(self, pid):
        self.asked.append(pid)
        return {"state": "waiting", "reason": "작업 중(busy)"}


def test_sessions_api_lists_and_adopts(tmp_path):
    h = tmp_path / "harness"
    (h / "tasks").mkdir(parents=True)
    tabs = Tabs(tmp_path / "tabs.json", lambda prompt=None: Console(["cmd"], cwd="."), lambda: 1, lambda: [])
    ad = FakeAdopter()
    c = TestClient(build_app(h, TOKEN, 8000, tabs, Console(["cmd"], cwd="."), adopter=ad), base_url=ORIGIN)
    assert c.get("/api/sessions").status_code == 401                      # 토큰 필요
    c.headers[HEADER] = TOKEN
    assert c.get("/api/sessions").json()["sessions"][0]["pid"] == 10
    assert c.post("/api/sessions/10/adopt").status_code == 403            # 쓰기는 Origin 필요
    c.headers["origin"] = ORIGIN
    assert c.post("/api/sessions/10/adopt").json()["state"] == "waiting"
    assert c.post("/api/sessions/x/adopt").status_code == 400
    assert ad.asked == [10]


def test_sessions_auto_switch(tmp_path):
    h = tmp_path / "harness"
    (h / "tasks").mkdir(parents=True)
    tabs = Tabs(tmp_path / "tabs.json", lambda prompt=None: Console(["cmd"], cwd="."), lambda: 1, lambda: [])
    ad = FakeAdopter()
    c = TestClient(build_app(h, TOKEN, 8000, tabs, Console(["cmd"], cwd="."), adopter=ad), base_url=ORIGIN)
    c.headers.update({HEADER: TOKEN, "origin": ORIGIN})
    assert c.get("/api/sessions").json()["auto"] is False
    assert c.post("/api/sessions/auto", json={"enabled": True}).json() == {"enabled": True}
    assert ad.auto is True
    assert c.post("/api/sessions/auto", json={"enabled": "yes"}).status_code == 400


def test_assign_api(tmp_path, monkeypatch):
    # P2b: 읽기·저장(검사기 거부 400, 충돌 409)·새로고침(실패 502), 쓰기는 Origin 필요
    monkeypatch.setenv("MAH_STATE", str(tmp_path / "state"))
    h = tmp_path / "harness"
    (h / "tasks").mkdir(parents=True)
    (h / "cache").mkdir()
    (h / "cache" / "models.json").write_text(json.dumps({"models": [
        {"vendor": "codex", "via": "codex", "id": "gpt-6.2-sol", "levels": ["low"], "assignable": True}]}), encoding="utf-8")
    tabs = Tabs(tmp_path / "tabs.json", lambda prompt=None: Console(["cmd"], cwd="."), lambda: 1, lambda: [])
    verdict = {"err": None}
    c = TestClient(build_app(h, TOKEN, 8000, tabs, Console(["cmd"], cwd="."), assign_check=lambda _: verdict["err"],
                             refresh=lambda _: "agy 없음"), base_url=ORIGIN)
    c.headers[HEADER] = TOKEN
    s = c.get("/api/assign").json()
    assert s["models"][0]["id"] == "gpt-6.2-sol" and s["hash"] == ""
    body = {"orchestrator": None, "slots": {"reviewer": {"model": "gpt-6.2-sol", "effort": "low"}}, "base_hash": ""}
    assert c.post("/api/assign", json=body).status_code == 403
    c.headers["origin"] = ORIGIN
    verdict["err"] = "reviewer: 거부"
    r = c.post("/api/assign", json=body)
    assert r.status_code == 400 and "reviewer: 거부" in r.json()["error"]
    verdict["err"] = None
    assert c.post("/api/assign", json=body).json()["slots"]["reviewer"]["model"] == "gpt-6.2-sol"
    assert c.post("/api/assign", json=body).status_code == 409
    assert c.post("/api/models/refresh").status_code == 502


class FakeConsole:
    def __init__(self, alive=True):
        self.alive, self.pid, self.sent = alive, (1 if alive else None), []

    def write(self, text):
        self.sent.append(text)

    def stop(self):
        pass


def test_feed_api_lists_and_types_into_project_tab(tmp_path):  # P3-D1·D4·D5
    h, st = tmp_path / "harness", tmp_path / "st"
    (h / "tasks").mkdir(parents=True)
    st.mkdir()
    rows = [{"id": "1-a", "kind": "human", "action": "land-blocked", "project": "a", "task": "job", "role": "codex-main"},
            {"id": "2-b", "kind": "human", "action": "land-blocked", "project": "zz", "task": "job", "role": "codex-main"},
            {"id": "3-c", "kind": "human", "action": "land-blocked", "project": "b", "task": "job", "role": "codex-main"}]
    (st / "feed.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    cons = {}
    tabs = Tabs(tmp_path / "tabs.json", lambda prompt=None: FakeConsole(), lambda: 2, lambda: ["a", "b"])
    cons["b"] = tabs.consoles[tabs.find("b")] = FakeConsole(alive=False)
    c = TestClient(build_app(h, TOKEN, 8000, tabs, Console(["cmd"], cwd="."), feed_dir=st), base_url=ORIGIN)
    c.headers.update({HEADER: TOKEN, "origin": ORIGIN})
    r = c.get("/api/feed")
    assert r.status_code == 200 and [i["id"] for i in r.json()["inbox"]] == ["1-a", "2-b", "3-c"]
    assert c.get("/api/feed", headers={"if-none-match": r.headers["etag"]}).status_code == 304

    r = c.post("/api/feed/1-a/act", json={"button": 1})
    assert r.status_code == 200 and r.json()["tab"] == tabs.find("a")
    assert tabs.consoles[tabs.find("a")].sent == ["feed:1-a 책상 버리기(discard)"]  # Enter 없음(P3-D5)
    assert c.post("/api/feed/2-b/act", json={"button": 0}).status_code == 409   # 그 프로젝트 탭 없음
    assert c.post("/api/feed/3-c/act", json={"button": 0}).status_code == 409   # 콘솔 꺼짐
    assert cons["b"].sent == []
    for fid, body in (("1-a", {"button": 9}), ("9-z", {"button": 0}), ("1-a", {"text": "rm"}), ("1-a", None)):
        assert c.post(f"/api/feed/{fid}/act", json=body).status_code == 400
    assert c.post("/api/feed/1-a/act", json={"button": 0}, headers={"origin": "http://evil"}).status_code == 403


def test_rules_api(tmp_path, monkeypatch):  # P3-D8: 쓰기는 검증기가 있을 때만, 사전 승인은 하네스 CLI 결과 그대로
    from mah_console import rules
    h = tmp_path / "harness"
    (h / "_shared" / "defaults").mkdir(parents=True)
    (h / "tasks").mkdir()
    (h / "_shared" / "defaults" / "guard.json").write_text('{"sensitive_paths":[".env"],"blocked_commands":[]}', encoding="utf-8")
    seen = []
    monkeypatch.setattr(rules, "approvals", lambda harness, py, body: seen.append(body) or ("거부됨" if body.get("repo") == "x" else None))
    monkeypatch.setattr(rules.subprocess, "run", lambda *a, **k: type("R", (), {"returncode": 0, "stdout": '{"entries":[]}', "stderr": ""})())
    tabs = Tabs(tmp_path / "tabs.json", lambda prompt=None: FakeConsole(), lambda: 1, lambda: [])
    mk = lambda check: TestClient(build_app(h, TOKEN, 8000, tabs, Console(["cmd"], cwd="."), check=check), base_url=ORIGIN)
    c = mk(lambda _: None)
    c.headers.update({HEADER: TOKEN, "origin": ORIGIN})
    s = c.get("/api/rules").json()
    assert s["guard"]["sensitive_paths"] == {"base": [".env"], "extra": []}
    r = c.post("/api/rules/guard", json={"key": "sensitive_paths_extra", "values": ["a/**"], "base_hash": s["hash"]})
    assert r.status_code == 200 and r.json()["guard"]["sensitive_paths"]["extra"] == ["a/**"]
    assert c.post("/api/rules/guard", json={"key": "sensitive_paths_extra", "values": [], "base_hash": "old"}).status_code == 409
    assert c.post("/api/rules/guard", json={"key": "nope", "values": [], "base_hash": r.json()["hash"]}).status_code == 400
    assert c.post("/api/rules/approvals", json={"op": "add", "repo": "D:/r"}).status_code == 200
    assert c.post("/api/rules/approvals", json={"op": "add", "repo": "x"}).json() == {"error": "거부됨"}
    c2 = mk(None)
    c2.headers.update({HEADER: TOKEN, "origin": ORIGIN})
    assert c2.post("/api/rules/guard", json={"key": "sensitive_paths_extra", "values": [], "base_hash": ""}).status_code == 503


class FakeLocal:  # P5 API 배선만 본다 — 판정은 test_local.py
    def __init__(self):
        self.calls = []

    def state(self):
        return {"models": [], "servers": []}

    def summary(self):
        return {"name": "Local", "state": "ok", "label": "● 대기", "windows": []}

    def start(self, model, port):
        from mah_console import local
        self.calls.append(("start", model, port))
        if model == "big":
            raise local.Invalid("예산 부족")
        if model == "busy":
            raise local.Busy("하네스 호출 중")

    def stop(self, port):
        from mah_console import local
        self.calls.append(("stop", port))
        if port != 8801:
            raise local.Invalid("우리 서버 아님")


def test_local_api(tmp_path, monkeypatch):  # P5-D3·D6·D7
    monkeypatch.setenv("MAH_USAGE_REFRESH", "0")
    tabs = Tabs(tmp_path / "tabs.json", lambda prompt=None: Console(["cmd"], cwd="."), lambda: 1, lambda: [])
    fake = FakeLocal()
    c = TestClient(build_app(r"D:\AI\multiagent-harness", TOKEN, 8000, tabs, Console(["cmd"], cwd="."), local=fake),
                   base_url=ORIGIN)
    c.headers.update({HEADER: TOKEN, "origin": ORIGIN})
    assert c.get("/api/local").json() == {"models": [], "servers": []}
    assert c.get("/api/usage").json()[-1]["name"] == "Local"
    assert c.post("/api/local/start", json={"model": "qwen3.5-9b", "port": 8801}).status_code == 200
    assert c.post("/api/local/start", json={"model": "big", "port": 8802}).status_code == 400
    assert c.post("/api/local/start", json={"model": "busy", "port": 8802}).status_code == 409
    assert c.post("/api/local/start", json={"model": 3}).status_code == 400
    assert c.post("/api/local/stop", json={"port": 8801}).status_code == 200
    assert c.post("/api/local/stop", json={"port": 9999}).status_code == 400
    assert ("start", "qwen3.5-9b", 8801) in fake.calls and ("stop", 8801) in fake.calls
    bare = TestClient(c.app, base_url=ORIGIN)
    assert bare.post("/api/local/stop", json={"port": 8801}, headers={HEADER: TOKEN}).status_code == 403  # Origin 없음
    tabs.stop_all()


def test_usage_refresh_now(tmp_path, monkeypatch):  # "지금 갱신": 새 값이어도 세 벤더를 모은다(force)
    from mah_console import server
    seen = []

    class Gate:
        @staticmethod
        def refresh(path, vendors, now, force=False):
            seen.append((vendors, force))

    monkeypatch.setattr(server, "load_gate", lambda harness: Gate)
    tabs = Tabs(tmp_path / "tabs.json", lambda prompt=None: Console(["cmd"], cwd="."), lambda: 1, lambda: [])
    c = TestClient(build_app(r"D:\AI\multiagent-harness", TOKEN, 8000, tabs, Console(["cmd"], cwd=".")), base_url=ORIGIN)
    c.headers.update({HEADER: TOKEN, "origin": ORIGIN})
    assert c.post("/api/usage/refresh").json() == {"ok": True}
    assert seen == [(["claude", "codex", "gemini"], True)]
    assert TestClient(c.app, base_url=ORIGIN).post("/api/usage/refresh", headers={HEADER: TOKEN}).status_code == 403
    tabs.stop_all()


def test_tab_history_resume_and_host(tmp_path, monkeypatch):
    # P7-D4·D6: 목록에 있던 세션만 잇고, 도는 탭에는 잇지 않는다. 호스트 값은 허용 목록만
    from mah_console import history
    h = tmp_path / "harness"
    (h / "tasks").mkdir(parents=True)
    tabs = Tabs(tmp_path / "tabs.json", lambda prompt=None, **kw: Console(["cmd"], cwd="."), lambda: 2, lambda: ["a"])
    resumed, asked = [], []
    monkeypatch.setattr(history, "listing", lambda host, cwd, running: [{"id": "s1", "title": "t", "at": 1}])
    monkeypatch.setattr(tabs, "resume", lambda tid, sid, cwd, plain: resumed.append((tid, sid)))
    ad = FakeAdopter()
    ad.live_sessions = lambda: set()
    ad.switch_host = lambda tid, host: asked.append((tid, host)) or {"state": "switched"}
    c = TestClient(build_app(h, TOKEN, 8000, tabs, Console(["cmd"], cwd="."), adopter=ad), base_url=ORIGIN)
    c.headers.update({HEADER: TOKEN, "origin": ORIGIN})
    assert c.get("/api/tabs/t1/history").json() == {"host": "claude", "sessions": [{"id": "s1", "title": "t", "at": 1}]}
    assert c.post("/api/tabs/t1/resume", json={"id": "evil --x"}).status_code == 400
    assert c.post("/api/tabs/t1/resume", json={"id": "s1"}).json()["state"] == "resumed" and resumed == [("t1", "s1")]
    assert c.post("/api/tabs/t9/resume", json={"id": "s1"}).status_code == 404
    assert c.post("/api/tabs/t1/host", json={"host": "gemini"}).status_code == 400
    assert c.post("/api/tabs/t1/host", json={"host": "codex"}).json() == {"state": "switched"} and asked == [("t1", "codex")]
    assert c.post("/api/tabs", json={"project": "a", "host": "codex"}).json()["id"] != "t1"
    assert c.post("/api/tabs", json={"project": "a", "host": "x"}).status_code == 400
    tabs.stop_all()
