"""Single-organisation deployment behind an authenticated, same-origin gateway."""
import os
import re
from collections import deque
from secrets import compare_digest
from time import monotonic
from urllib.parse import urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse


def deployment(mode, origins):
    environment = os.getenv("SHRAMII_ENV", "demo")
    if environment == "demo":
        return None
    if environment != "production":
        raise RuntimeError("SHRAMII_ENV must be demo or production")
    if mode != "database" or os.getenv("SHRAMII_ROLL_DEMO_DATE") == "1":
        raise RuntimeError("Production requires database storage without demo date rolling")
    if not os.getenv("DATABASE_URL") or "local_demo" in os.environ["DATABASE_URL"] or not os.getenv("MONGODB_URI"):
        raise RuntimeError("Configure dedicated production database URLs")
    if not origins or any(urlsplit(s).scheme != "https" or not urlsplit(s).hostname or
                          "*" in s or urlsplit(s).path or urlsplit(s).query or urlsplit(s).fragment
                          for s in origins):
        raise RuntimeError("Set explicit HTTPS browser origins for production")
    if any(os.getenv(name, "").lower() in {"1", "true"} for name in ("LANGCHAIN_TRACING_V2", "LANGSMITH_TRACING")):
        raise RuntimeError("Disable hosted conversation tracing in production")
    if os.getenv("GROQ_API_KEY") and os.getenv("SHRAMII_ALLOW_GROQ") != "1":
        raise RuntimeError("Remove GROQ_API_KEY or explicitly enable third-party processing")
    secret = os.getenv("SHRAMII_GATEWAY_TOKEN", "")
    if not re.fullmatch(r"[a-zA-Z0-9_-]{43,}", secret):
        raise RuntimeError("Configure a random SHRAMII_GATEWAY_TOKEN of at least 43 URL-safe characters")
    return secret


class OperatorAccess:
    def __init__(self, app, secret, origins):
        self.app, self.secret, self.origins = app, secret, origins
        self.budgets = {}

    def allowed(self, actor, audio):
        now = monotonic()
        key = (actor, audio)
        if key not in self.budgets and len(self.budgets) >= 2000:
            self.budgets = {k: v for k, v in self.budgets.items() if v and v[-1] > now - 60}
            if len(self.budgets) >= 2000:
                return False
        events = self.budgets.setdefault(key, deque())
        while events and events[0] <= now - 60:
            events.popleft()
        if len(events) >= (10 if audio else 60):
            return False
        events.append(now)
        return True

    async def __call__(self, scope, receive, send):
        if scope["type"] not in {"http", "websocket"}:
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        socket = scope["type"] == "websocket"
        write = scope.get("method") == "POST"
        actor = "demo-operator"
        if self.secret and scope["path"] not in {"/api/health", "/api/ready"}:
            actor = headers.get("x-shramii-operator", "")
            token = headers.get("authorization", "")
            if (not compare_digest(token.encode(), ("Bearer " + self.secret).encode())
                    or not re.fullmatch(r"[\w.@+-]{1,100}", actor, re.ASCII)
                    or actor == "system"):
                if socket:
                    return await send({"type": "websocket.close", "code": 1008})
                return await JSONResponse({"detail": "Operator sign-in required."}, 401)(scope, receive, send)
            if (socket or write) and headers.get("origin") not in self.origins:
                if socket:
                    return await send({"type": "websocket.close", "code": 1008})
                return await JSONResponse({"detail": "Origin rejected."}, 403)(scope, receive, send)
            if write and not self.allowed(actor, scope["path"].rstrip("/") == "/api/speech/transcribe"):
                return await JSONResponse({"detail": "Request limit reached. Try again shortly."}, 429,
                                          headers={"Retry-After": "60"})(scope, receive, send)
        scope.setdefault("state", {})["operator"] = actor
        scope["state"]["demo"] = not self.secret

        async def protected_send(message):
            if message["type"] == "http.response.start":
                response = MutableHeaders(scope=message)
                response["Cache-Control"] = "no-store"
                response["X-Content-Type-Options"] = "nosniff"
            await send(message)
        await self.app(scope, receive, protected_send)
