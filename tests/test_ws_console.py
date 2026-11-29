# /ws/console 중계(입력·출력·버퍼 재전송·제어 메시지·연결 교체) 회귀 테스트. cmd로 시험한다.
import json

import pytest
from starlette.testclient import TestClient

from mah_console.console import Console
from mah_console.server import COOKIE, console_route, create_app

TOKEN = "t" * 43
HDR = {"host": "127.0.0.1:8000", "origin": "http://127.0.0.1:8000"}


@pytest.fixture
def setup():
    con = Console(["cmd"], cwd=".")
    con.start()
    c = TestClient(create_app(token=TOKEN, port=8000, routes=[console_route(con)]), base_url=HDR["origin"])
    c.cookies.set(COOKIE, TOKEN)
    yield con, c
    con.stop()


def read_until(ws, needle, limit=200):
    got = b""
    for _ in range(limit):
        m = ws.receive()
        if m.get("bytes"):
            got += m["bytes"]
        elif m.get("text"):
            got += m["text"].encode()
        if needle in got:
            return got
    raise AssertionError(got[-300:])


def test_input_output_and_buffer_replay(setup):
    con, c = setup
    with c.websocket_connect("/ws/console", headers=HDR) as ws:
        ws.send_bytes("echo ws-first\r".encode())
        read_until(ws, b"ws-first")
        ws.send_text(json.dumps({"type": "resize", "cols": 120, "rows": 40}))
    with c.websocket_connect("/ws/console", headers=HDR) as ws:  # 다시 붙으면 이전 출력부터 받는다
        read_until(ws, b"ws-first")


def test_exit_and_restart(setup):
    con, c = setup
    with c.websocket_connect("/ws/console", headers=HDR) as ws:
        ws.send_bytes(b"exit\r")
        read_until(ws, b'"type": "exit"')
        ws.send_text(json.dumps({"type": "restart"}))
        ws.send_bytes("echo again-ok\r".encode())
        read_until(ws, b"again-ok")


def test_new_connection_replaces_old(setup):
    con, c = setup
    with c.websocket_connect("/ws/console", headers=HDR) as ws1:
        ws1.receive()
        with c.websocket_connect("/ws/console", headers=HDR) as ws2:
            ws2.receive()
            types = []
            for _ in range(200):  # TestClient의 receive()는 서버 close를 예외 대신 메시지로 돌려준다
                types.append(ws1.receive()["type"])
                if types[-1] == "websocket.close":
                    break
            assert types[-1] == "websocket.close"


def test_unstarted_console_starts_on_first_connect():
    con = Console(["cmd"], cwd=".")
    c = TestClient(create_app(token=TOKEN, port=8000, routes=[console_route(con, "/ws/console/pwsh")]),
                   base_url=HDR["origin"])
    c.cookies.set(COOKIE, TOKEN)
    try:
        assert con.pid is None
        with c.websocket_connect("/ws/console/pwsh", headers=HDR) as ws:
            ws.send_bytes(b"echo lazy-ok" + bytes([13]))
            read_until(ws, b"lazy-ok")
        assert con.alive
    finally:
        con.stop()
