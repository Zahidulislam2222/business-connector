"""One careful way to call a provider: time limits, size limit, and an honest answer to "did it happen?"."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import httpx

from ..settings import Settings

log = logging.getLogger(__name__)
NAMES = {"hubspot": "HubSpot", "google": "Google Calendar", "stripe": "Stripe"}
RETRY_STATUSES = {429, 502, 503, 504}


class ProviderProblem(Exception):
    """A provider call that did not work. `message` is safe to show; it never contains provider text."""

    text = "{name} did not accept the request."

    def __init__(self, provider: str, message: str | None = None) -> None:
        self.provider = provider
        self.message = message or self.text.format(name=NAMES[provider])
        super().__init__(self.message)


class NotConnected(ProviderProblem):
    text = "{name} is not connected. The owner can connect it on the Connections page."


class AccessLost(ProviderProblem):
    text = "{name} no longer accepts the saved access. The owner needs to reconnect it on the Connections page."


class NotAllowed(ProviderProblem):
    text = "{name} does not allow this with the access it gave. The owner can disconnect it and connect again with more."


class Unavailable(ProviderProblem):
    text = "{name} is not answering right now. Nothing was changed. Please try again in a few minutes."


class TooBusy(ProviderProblem):
    text = "{name} is limiting requests right now. Nothing was changed. Please try again in a minute."


class NotFound(ProviderProblem):
    text = "{name} could not find that record."


class AlreadyThere(ProviderProblem):
    text = "{name} already has this record."


class Changed(ProviderProblem):
    text = "The record in {name} was changed after this request was made, so nothing was done."


class Unsure(ProviderProblem):
    """The change may or may not have happened. It must be checked by reading, never sent again."""

    text = "{name} did not confirm the change, so it is not certain that it happened."


STATUS_PROBLEMS: dict[int, type[ProviderProblem]] = {
    401: AccessLost,
    403: NotAllowed,
    404: NotFound,
    409: AlreadyThere,
    410: NotFound,
    412: Changed,
    429: TooBusy,
}


class ProviderHttp:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._settings = settings
        self._client = httpx.AsyncClient(
            timeout=settings.provider_timeout,
            follow_redirects=False,
            trust_env=False,
            limits=httpx.Limits(max_connections=settings.provider_connections),
            transport=transport,
            headers={"User-Agent": "business-connector/1"},
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def read(self, provider: str, method: str, url: str, **options: Any) -> dict[str, Any]:
        """A call that changes nothing. It is tried once more after a short wait."""
        wait = self._settings.provider_retry_wait
        try:
            status, headers, body = await self._send(method, url, options)
            if status not in RETRY_STATUSES:
                return self._result(provider, status, body, changes=False)
            if headers.get("retry-after", "").isdigit():
                wait = min(float(headers["retry-after"]), self._settings.provider_retry_wait_max)
        except (httpx.TransportError, TimeoutError):
            log.info("provider no answer provider=%s, trying once more", provider)
        await asyncio.sleep(wait)
        try:
            status, _, body = await self._send(method, url, options)
        except (httpx.TransportError, TimeoutError) as problem:
            raise Unavailable(provider) from problem
        return self._result(provider, status, body, changes=False)

    async def change(self, provider: str, method: str, url: str, **options: Any) -> dict[str, Any]:
        """A call that changes something. It is sent exactly once."""
        try:
            status, _, body = await self._send(method, url, options)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as problem:
            raise Unavailable(provider) from problem  # no connection was made, so nothing was sent
        except (httpx.TransportError, TimeoutError) as problem:
            raise Unsure(provider) from problem
        return self._result(provider, status, body, changes=True)

    async def _send(self, method: str, url: str, options: dict[str, Any]) -> tuple[int, httpx.Headers, bytes]:
        limit = self._settings.provider_max_bytes
        async with (
            asyncio.timeout(self._settings.provider_deadline),
            self._client.stream(method, url, **options) as response,
        ):
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body += chunk
                if len(body) > limit:
                    raise httpx.ReadError("answer too large")
            return response.status_code, response.headers, bytes(body)

    @staticmethod
    def _result(provider: str, status: int, body: bytes, *, changes: bool) -> dict[str, Any]:
        lost = Unsure if changes else Unavailable
        if status == 204:
            return {}
        if 200 <= status < 300:
            try:
                value = json.loads(body)
            except ValueError as problem:
                raise lost(provider) from problem
            if not isinstance(value, dict):
                raise lost(provider)
            return value
        log.info("provider refused provider=%s status=%s change=%s", provider, status, changes)
        if status >= 500 or status == 408:
            raise lost(provider)
        if status == 403 and b"ateLimitExceeded" in body:  # Google reports its limits as 403
            raise TooBusy(provider)
        raise STATUS_PROBLEMS.get(status, ProviderProblem)(provider)
