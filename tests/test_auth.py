# 접속 보안(토큰·쿠키·Host·Origin) 회귀 테스트.
from pathlib import Path

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from starlette.responses import JSONResponse
from starlette.routing import Route, WebSocketRoute

from mah_console.server import COOKIE, create_app

TOKEN = "t" * 43
ORIGIN = "http://127.0.0.1:8000"
HOST = {"host": "127.0.0.1:8000"}  # TestClient는 WS에서 base_url과 무관하게 Host를 testserver로 보낸다


async def ping(request):
    return JSONResponse({"ok": True})


async def ws_ping(ws):
    await ws.accept()
    await ws.send_text("pong")
    await ws.close()


ROUTES = [Route("/api/ping", ping), WebSocketRoute("/ws/ping", ws_ping)]


def client():
    return TestClient(create_app(token=TOKEN, port=8000, routes=ROUTES), base_url=ORIGIN)


def authed():
    c = client()
    c.cookies.set(COOKIE, TOKEN)
    return c


def test_root_without_token_is_401():
    assert client().get("/").status_code == 401


def test_wrong_token_is_401():
    assert client().get("/?t=wrong").status_code == 401


def test_token_sets_cookie_and_redirects():
    r = client().get(f"/?t={TOKEN}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    sc = r.headers["set-cookie"]
    assert f"{COOKIE}={TOKEN}" in sc and "HttpOnly" in sc and "SameSite=strict" in sc


def test_cookie_grants_api():
    assert authed().get("/api/ping").status_code == 200
    assert client().get("/api/ping").status_code == 401


def test_foreign_host_is_403():
    assert authed().get("/api/ping", headers={"host": "evil.example:8000"}).status_code == 403


@pytest.mark.parametrize("headers", [{}, {"origin": "http://evil.example"}, {"origin": "http://localhost:8000"}])
def test_ws_bad_origin_rejected(headers):
    with pytest.raises(WebSocketDisconnect):
        with authed().websocket_connect("/ws/ping", headers={**HOST, **headers}) as ws:
            ws.receive_text()


def test_ws_without_cookie_rejected():
    with pytest.raises(WebSocketDisconnect):
        with client().websocket_connect("/ws/ping", headers={**HOST, "origin": ORIGIN}) as ws:
            ws.receive_text()


def test_ws_foreign_host_rejected():
    with pytest.raises(WebSocketDisconnect):
        with authed().websocket_connect("/ws/ping", headers={"host": "evil.example:8000", "origin": ORIGIN}) as ws:
            ws.receive_text()


def test_ws_ok():
    with authed().websocket_connect("/ws/ping", headers={**HOST, "origin": ORIGIN}) as ws:
        assert ws.receive_text() == "pong"


def test_built_app_serves_page_usage_and_static_only_when_authed():
    from mah_console.console import Console
    from mah_console.server import build_app
    from mah_console.tabs import Tabs
    import tempfile
    tabs = Tabs(Path(tempfile.mkdtemp()) / "tabs.json", lambda prompt=None: Console(["cmd"], cwd="."), lambda: 1, lambda: [])
    c = TestClient(build_app(r"D:\AI\multiagent-harness", TOKEN, 8000, tabs, Console(["cmd"], cwd=".")), base_url=ORIGIN)
    for path in ("/", "/api/usage", "/static/app.js", "/static/vendor/xterm/xterm.js"):
        assert c.get(path).status_code == 401, path
    c.cookies.set(COOKIE, TOKEN)
    assert "xterm.js" in c.get("/").text
    assert [v["name"] for v in c.get("/api/usage").json()] == ["Claude", "Codex", "Gemini"]
    assert c.get("/static/app.js").status_code == 200
