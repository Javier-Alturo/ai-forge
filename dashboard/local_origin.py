"""Only the dashboard's own pages may talk to the dashboard.

Binding to 127.0.0.1 does not stop a web page open in the user's browser from calling it, and CORS
does not apply to WebSockets at all. So every HTTP request and WebSocket is checked here:
  - Host must be a local name (stops DNS rebinding: evil.example resolving to 127.0.0.1).
  - Origin, which browsers send and pages cannot change, must be this same server.
Clients that are not browsers (curl, scripts) send no Origin and are let through.

AIFORGE_DASHBOARD_HOSTS adds host names, comma-separated, e.g. to open it from another machine.
"""

from __future__ import annotations

import os
from urllib.parse import urlsplit

from starlette.responses import PlainTextResponse

LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


def allowed_hosts() -> set[str]:
    extra = os.environ.get("AIFORGE_DASHBOARD_HOSTS", "")
    return LOCAL_HOSTS | {h.strip().lower() for h in extra.split(",") if h.strip()}


def is_allowed(host: str, origin: str | None) -> bool:
    try:
        if urlsplit(f"//{host}").hostname not in allowed_hosts():
            return False
        return origin is None or urlsplit(origin).netloc.lower() == host.lower()
    except ValueError:
        return False


class LocalOriginMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        if is_allowed(headers.get("host", ""), headers.get("origin")):
            return await self.app(scope, receive, send)
        if scope["type"] == "websocket":
            await receive()  # websocket.connect
            return await send({"type": "websocket.close", "code": 1008})
        return await PlainTextResponse("Origin not allowed", status_code=403)(scope, receive, send)
