"""The front door for every request, before Django or the Claude connection sees it."""

from __future__ import annotations

import logging
import re
import time
import uuid
from collections import OrderedDict

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from connector.crypto import digest
from connector.limits import Limits
from connector.settings import Settings

log = logging.getLogger("connector.requests")
SECRET_PATH = re.compile(r"^(/welcome/).+")
FILE_PATH = re.compile(r"/api/v1/files/[0-9a-fA-F]{8}(-?[0-9a-fA-F]{4}){3}-?[0-9a-fA-F]{12}")
PAGE_POLICY = (
    "default-src 'none'; style-src 'self'; img-src 'self' data:; form-action 'self'; "
    "base-uri 'none'; frame-ancestors 'none'"
)


REMEMBERED = 10_000


def has_token(path: str) -> bool:
    return path == "/mcp" or path.startswith("/api/v1/")


class TooLarge(Exception):
    pass


class Guard:
    """Limits, safe headers and one log line for every request. Tokens and search words are never logged."""

    def __init__(self, app: ASGIApp, settings: Settings, limits: Limits) -> None:
        self._app, self._settings, self._limits = app, settings, limits
        self._welcome: OrderedDict[bytes, None] = OrderedDict()  # hashes of tokens that were accepted lately

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        started, path, status = time.perf_counter(), scope["path"], 500
        request_id = uuid.uuid4().hex[:16]
        headers = Headers(scope=scope)
        address = scope["client"][0] if scope.get("client") else "unknown"

        async def answer(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                self._add_headers(MutableHeaders(scope=message), path, request_id)
            await send(message)

        refusal = self._refuse(path, scope["method"], address, headers)
        app: ASGIApp = refusal or self._app
        try:
            await app(scope, self._bounded(receive, self._largest(path, scope["method"])), answer)
        except TooLarge:
            await JSONResponse({"error": "too_large"}, 413)(scope, receive, answer)
        finally:
            if has_token(path):
                self._remember(address, digest(headers.get("authorization", "")), status)
            if path != "/healthz":
                log.info(
                    "request id=%s method=%s path=%s status=%s ms=%.0f",
                    request_id,
                    scope["method"],
                    SECRET_PATH.sub(r"\1-", path)[:200],
                    status,
                    (time.perf_counter() - started) * 1000,
                )

    def _largest(self, path: str, method: str) -> int:
        """Files are read piece by piece, and only after the token was checked (api/streams.py)."""
        if method == "PUT" and FILE_PATH.fullmatch(path):
            return max(self._settings.voice_max_bytes, self._settings.photo_max_bytes)
        return self._settings.api_body_bytes if path.startswith("/api/v1/") else self._settings.max_body_bytes

    def _refuse(self, path: str, method: str, address: str, headers: Headers) -> JSONResponse | None:
        if path == "/healthz":
            return None
        if path != "/readyz" and headers.get("host", "").lower() != self._settings.host_header:
            return JSONResponse({"error": "unknown_host"}, 421)
        length = headers.get("content-length", "0")
        if not length.isdecimal() or int(length) > self._largest(path, method):
            return JSONResponse({"error": "too_large"}, 413)
        busy = JSONResponse({"error": "too_many_requests"}, 429, {"Retry-After": "60"})
        rate = self._settings.page_rate
        if has_token(path):
            # Claude's own servers and phones of one network share addresses, so here only refused tokens count
            # for an address. Accepted calls are limited for each connection (connector/tools.py) and each
            # device (api/views.py) instead.
            known = digest(headers.get("authorization", "")) in self._welcome
            return None if known or not self._limits.used_up("refused", address, rate) else busy
        if path == "/register" and not self._limits.allow("register", address, self._settings.register_rate):
            return busy
        return None if self._limits.allow("page", address, rate) else busy

    def _remember(self, address: str, token: bytes, status: int) -> None:
        if status in (401, 426):  # 426: the app version is missing or too old, which is checked before the token
            if status == 401:
                self._welcome.pop(token, None)
            self._limits.allow("refused", address, self._settings.page_rate)
        elif status < 300 or status in (404, 409, 410, 422, 428):  # the token was accepted; the rest was not
            self._welcome[token] = None
            self._welcome.move_to_end(token)
            if len(self._welcome) > REMEMBERED:
                self._welcome.popitem(last=False)

    def _bounded(self, receive: Receive, largest: int) -> Receive:
        total = 0

        async def read() -> Message:
            nonlocal total
            message = await receive()
            total += len(message.get("body", b""))
            if total > largest:
                raise TooLarge
            return message

        return read

    def _add_headers(self, headers: MutableHeaders, path: str, request_id: str) -> None:
        headers["X-Request-ID"] = request_id
        headers["X-Content-Type-Options"] = "nosniff"
        headers["Referrer-Policy"] = "same-origin"
        headers["Content-Security-Policy"] = PAGE_POLICY
        headers["Permissions-Policy"] = "camera=(), geolocation=(), microphone=(), payment=()"
        headers["Cross-Origin-Opener-Policy"] = "same-origin"
        headers["Cache-Control"] = "public, max-age=3600" if path.startswith("/static/") else "no-store"
        if self._settings.secure:
            headers["Strict-Transport-Security"] = "max-age=31536000"
