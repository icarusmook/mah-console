# Starlette 앱: 모든 요청에 Host·쿠키 토큰을, WebSocket에 Origin을 확인하고 라우트를 붙인다.
import asyncio
import hmac
import json
from datetime import datetime, timezone
from pathlib import Path

from starlette.applications import Starlette
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse
from starlette.routing import Mount, Route, WebSocketRoute
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocketDisconnect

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


def console_route(console, path="/ws/console"):
    """콘솔 하나의 WS. 연결은 하나만 둔다. 새 연결이 오면 이전 연결을 닫고, 버퍼부터 보낸 뒤 실시간 출력을 잇는다.
    아직 시작 안 한 세션은 첫 연결 때 시작한다(PowerShell 탭)."""
    current = {"ws": None, "push": None}
    replaced = object()  # 이전 연결에 보내는 신호: 자기 루프에서 스스로 닫는다

    async def endpoint(ws):
        await ws.accept()
        loop, q = asyncio.get_running_loop(), asyncio.Queue()
        push = lambda item: loop.call_soon_threadsafe(q.put_nowait, item)
        if current["push"] is not None:
            current["push"](replaced)
        current.update(ws=ws, push=push)
        if console.pid is None:
            await asyncio.to_thread(console.start)
        console.on_exit = lambda code: push({"type": "exit", "code": code})
        await ws.send_bytes(console.attach(push))
        if not console.alive and console.exit_code is not None:
            push({"type": "exit", "code": console.exit_code})

        async def sender():
            while True:
                item = await q.get()
                if item is replaced:
                    return await ws.close(4000)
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
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            task.cancel()
            if current["ws"] is ws:
                current.update(ws=None, push=None)
                console.attach(None)

    return WebSocketRoute(path, endpoint)


def create_app(token, port, routes=()):
    return Guard(Starlette(routes=list(routes)), token, port)


def build_app(harness, token, port, consoles):
    """consoles: {이름: Console}. 이름마다 /ws/console/<이름>을 연다."""
    async def index(request):
        return FileResponse(STATIC / "index.html")

    async def usage(request):
        try:
            gate = load_gate(harness)
        except RuntimeError as e:
            return JSONResponse({"error": str(e)}, 500)
        return JSONResponse(summarize(Path(harness) / "_shared" / "usage.json", datetime.now(timezone.utc), gate))

    return create_app(token, port, [Route("/", index), Route("/api/usage", usage),
                                    Mount("/static", StaticFiles(directory=STATIC)),
                                    *(console_route(c, f"/ws/console/{n}") for n, c in consoles.items())])
