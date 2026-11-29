# Starlette 앱: 모든 요청에 Host·쿠키 토큰을, WebSocket에 Origin을 확인하고 라우트를 붙인다.
import hmac

from starlette.applications import Starlette
from starlette.responses import PlainTextResponse, RedirectResponse

COOKIE = "mah_console"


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


def create_app(token, port, routes=()):
    return Guard(Starlette(routes=list(routes)), token, port)
