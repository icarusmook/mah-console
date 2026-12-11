# 접속 보안(헤더 토큰·Host·Origin, 쿠키 미사용) 회귀 테스트.
from pathlib import Path

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from starlette.responses import JSONResponse
from starlette.routing import Route, WebSocketRoute

from mah_console.server import HEADER, create_app

TOKEN = "t" * 43
ORIGIN = "http://127.0.0.1:8000"
HOST = {"host": "127.0.0.1:8000"}  # TestClient는 WS에서 base_url과 무관하게 Host를 testserver로 보낸다


async def ping(request):
    return JSONResponse({"ok": True})


async def ws_ping(ws):
    await ws.accept()
    await ws.send_text("pong")
    await ws.close()


ROUTES = [Route("/api/ping", ping, methods=["GET", "POST"]), WebSocketRoute("/ws/ping", ws_ping)]


def client():
    return TestClient(create_app(token=TOKEN, port=8000, routes=ROUTES), base_url=ORIGIN)


def authed():
    c = client()
    c.headers[HEADER] = TOKEN
    return c


def test_page_and_static_need_no_token_but_api_does():
    assert client().get("/api/ping").status_code == 401
    assert client().get("/api/ping", headers={HEADER: "wrong"}).status_code == 401
    assert authed().get("/api/ping").status_code == 200


def test_cookie_and_query_token_are_not_accepted_for_http():
    c = client()
    c.cookies.set("mah_console", TOKEN)                       # 예전 쿠키 방식: 다른 포트로도 실리므로 받지 않는다
    assert c.get("/api/ping").status_code == 401
    assert client().get(f"/api/ping?t={TOKEN}").status_code == 401
    r = client().get(f"/?t={TOKEN}", follow_redirects=False)
    assert "set-cookie" not in r.headers


def test_foreign_host_is_403():
    assert authed().get("/api/ping", headers={"host": "evil.example:8000"}).status_code == 403


@pytest.mark.parametrize("origin", [None, "http://127.0.0.1:9999", "http://evil.example"])
def test_write_needs_same_origin(origin):
    hdr = {"origin": origin} if origin else {}
    assert authed().post("/api/ping", headers=hdr).status_code == 403
    assert authed().post("/api/ping", headers={"origin": ORIGIN}).status_code == 200


@pytest.mark.parametrize("headers", [{}, {"origin": "http://evil.example"}, {"origin": "http://127.0.0.1:9999"}])
def test_ws_bad_origin_rejected(headers):
    with pytest.raises(WebSocketDisconnect):
        with authed().websocket_connect("/ws/ping", headers={**HOST, **headers}) as ws:
            ws.receive_text()


def test_ws_without_token_rejected():
    c = client()
    c.cookies.set("mah_console", TOKEN)
    for path in ("/ws/ping", "/ws/ping?t=wrong"):
        with pytest.raises(WebSocketDisconnect):
            with c.websocket_connect(path, headers={**HOST, "origin": ORIGIN}) as ws:
                ws.receive_text()


def test_ws_foreign_host_rejected():
    with pytest.raises(WebSocketDisconnect):
        with authed().websocket_connect("/ws/ping", headers={"host": "evil.example:8000", "origin": ORIGIN}) as ws:
            ws.receive_text()


def test_ws_ok_with_header_or_query():
    with authed().websocket_connect("/ws/ping", headers={**HOST, "origin": ORIGIN}) as ws:
        assert ws.receive_text() == "pong"
    with client().websocket_connect(f"/ws/ping?t={TOKEN}", headers={**HOST, "origin": ORIGIN}) as ws:
        assert ws.receive_text() == "pong"


def test_built_app_serves_page_and_static_but_guards_api():
    from mah_console.console import Console
    from mah_console.server import build_app
    from mah_console.tabs import Tabs
    import tempfile
    tabs = Tabs(Path(tempfile.mkdtemp()) / "tabs.json", lambda prompt=None: Console(["cmd"], cwd="."), lambda: 1, lambda: [])
    c = TestClient(build_app(r"D:\AI\multiagent-harness", TOKEN, 8000, tabs, Console(["cmd"], cwd=".")), base_url=ORIGIN)
    assert "xterm.js" in c.get("/").text and c.get("/static/app.js").status_code == 200 and c.get("/static/app.js").headers["cache-control"] == "no-cache"
    assert c.get("/static/guide.html").status_code == 200 and c.get("/static/tour.html").status_code == 200 and "/static/tour.html" in c.get("/").text  # ❓ 설명서
    for path in ("/api/usage", "/api/tabs", "/api/params"):
        assert c.get(path).status_code == 401, path
    c.headers[HEADER] = TOKEN
    assert [v["name"] for v in c.get("/api/usage").json()] == ["Claude", "Codex", "Gemini"]
