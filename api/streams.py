"""Files and the export. These run beside Django, so that an upload goes to the disk piece by piece and a large
download never sits in memory."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
from collections import Counter
from collections.abc import AsyncIterator, Iterator
from dataclasses import asdict
from datetime import timedelta
from typing import IO, Any
from uuid import UUID

from asgiref.sync import sync_to_async
from django.db import IntegrityError
from django.http import HttpResponse
from django.utils import timezone
from starlette.requests import ClientDisconnect, Request
from starlette.responses import Response, StreamingResponse
from starlette.routing import Route

from connector.data import SYNC_LOCK, business, in_db, one_at_a_time
from connector.parts import Parts
from connector.sessions import brings_session
from intake.captures import file_arrived, remove_photo
from intake.files import MEDIA, NotThere
from intake.models import File
from paperwork.export import export
from paperwork.records import Refused, refuse_purged

from . import wire
from .access import DeviceCaller, NotAllowed
from .views import Asked, problem, refusal, who_asks

log = logging.getLogger("connector.api")
SHA256 = re.compile(r"[0-9a-f]{64}")
CHUNK = 64 * 1024


def as_starlette(answer: HttpResponse) -> Response:
    """The JSON answers are shared with the Django side."""
    headers = {name: value for name, value in answer.items() if name.lower() != "content-type"}
    return Response(answer.content, answer.status_code, headers, "application/json")


async def pieces_of(source: Iterator[bytes]) -> AsyncIterator[bytes]:
    take = sync_to_async(lambda: next(source, None), thread_sensitive=False)
    while (piece := await take()) is not None:
        yield piece


async def make_export(parts: Parts, tenant: UUID) -> tuple[IO[bytes], dict[str, str]]:
    """The file lives only until it is sent. At most a few a minute for one business."""
    if not parts.limits.allow("export", str(tenant), parts.settings.export_rate):
        raise Refused("too_many_requests", "Too many exports in a short time. Please wait a minute.", 429)
    async with parts.exports:
        made = await in_db(export, tenant, parts.store, parts.settings)
    size = made.seek(0, 2)
    made.seek(0)
    return made, {
        "Content-Length": str(size),
        "Content-Disposition": 'attachment; filename="business-connector-export.zip"',
    }


async def send_and_close(made: IO[bytes]) -> AsyncIterator[bytes]:
    try:
        async for piece in pieces_of(iter(lambda: made.read(CHUNK), b"")):
            yield piece
    finally:
        with contextlib.suppress(OSError):
            made.close()


class Streams:
    def __init__(self, parts: Parts) -> None:
        self._parts = parts
        self._uploads: Counter[UUID] = Counter()  # uploads that run now, for each business

    def routes(self) -> list[Route]:
        return [
            Route("/api/v1/files/{file_id:uuid}", self.file, methods=["GET", "PUT", "DELETE"]),
            Route("/api/v1/export", self.everything, methods=["GET"]),
        ]

    async def _guarded(self, request: Request, work: Any) -> Response:
        if request.method not in ("GET", "HEAD") and brings_session(request.cookies):
            return as_starlette(problem(403, "from_a_browser", "Only the app can do this."))
        try:
            who = await who_asks(
                Asked(
                    request.method,
                    request.url.path,
                    request.headers.get("authorization", ""),
                    request.headers.get("dpop", ""),
                    request.headers.get("x-app-version", ""),
                )
            )
            return await work(who)  # type: ignore[no-any-return]
        except NotAllowed as reason:
            return as_starlette(refusal(reason))
        except Refused as reason:
            return as_starlette(problem(reason.status, reason.code, reason.words, **reason.more))
        except ClientDisconnect:
            return Response(status_code=400)  # nobody is there to read it; the unnamed file is already gone

    async def file(self, request: Request) -> Response:
        file_id: UUID = request.path_params["file_id"]

        async def work(who: DeviceCaller) -> Response:
            tenant = who.owner.tenant_id
            if request.method == "PUT":
                return await self._receive(request, tenant, file_id)
            if request.method == "DELETE":
                await in_db(self._remove, tenant, file_id)
                return Response('{"done":true}', media_type="application/json")
            return await self._give(tenant, file_id)

        return await self._guarded(request, work)

    # Uploads

    def _before(self, tenant: UUID, file_id: UUID, sha256: str, kind: str) -> File | None:
        with business(tenant):
            found = File.objects.filter(pk=file_id).first()
            if found is None:
                refuse_purged(file_id)
                return None
            if found.gone_at is not None:
                raise Refused("removed_elsewhere", "This file was removed.", 410)
            if (found.sha256, found.kind) != (sha256, kind):
                raise Refused("id_taken", "Another file already has this id.")
            return found if self._parts.store.exists(found.stored_as) else None

    async def _receive(self, request: Request, tenant: UUID, file_id: UUID) -> Response:
        """One file, sent as the plain body. Sending it again changes nothing."""
        kinds = {MEDIA[name]: name for name in ("voice", "photo")}
        kind = kinds.get(request.headers.get("content-type", ""))
        sha256 = request.headers.get("x-content-sha256", "")
        if kind is None or not SHA256.fullmatch(sha256):
            raise Refused("wrong_type", "Send a JPEG photo or an M4A voice file with its checksum.", 415)
        found = await in_db(self._before, tenant, file_id, sha256, kind)
        if found is None:
            if not await sync_to_async(self._parts.store.room_left, thread_sensitive=False)():
                raise Refused("uploads_paused", "Uploads are paused. Your note stays on this device.", 503)
            with self._place(tenant):
                stored = await self._parts.store.receive(tenant, file_id, kind, sha256, self._steady(request))
            try:
                found = await in_db(self._keep, tenant, file_id, kind, stored)
            except IntegrityError as reason:
                await in_db(self._parts.store.delete, stored.stored_as)
                raise Refused("id_taken", "This id cannot be used.") from reason
        body = wire.FileOut.model_validate(found).model_dump_json()
        return Response(body, media_type="application/json")

    @contextlib.contextmanager
    def _place(self, tenant: UUID) -> Iterator[None]:
        """One slow phone never keeps another business waiting."""
        settings = self._parts.settings
        if (
            self._uploads[tenant] >= settings.uploads_per_business
            or self._uploads.total() >= settings.uploads_at_once
        ):
            raise Refused("too_many_requests", "Other files are still on their way. Try again shortly.", 429)
        self._uploads[tenant] += 1
        try:
            yield
        finally:
            self._uploads[tenant] -= 1
            if not self._uploads[tenant]:
                del self._uploads[tenant]

    async def _steady(self, request: Request) -> AsyncIterator[bytes]:
        """The body, as long as it keeps coming."""
        settings, stream = self._parts.settings, aiter(request.stream())
        ends = time.monotonic() + settings.upload_seconds
        while True:
            left = min(settings.upload_pause_seconds, ends - time.monotonic())
            try:
                piece = await asyncio.wait_for(anext(stream), max(left, 0))
            except StopAsyncIteration:
                return
            except TimeoutError as reason:
                raise Refused("too_slow", "The file came too slowly. It stays on your device.", 503) from reason
            yield piece

    def _keep(self, tenant: UUID, file_id: UUID, kind: str, stored: Any) -> File:
        settings, values = self._parts.settings, asdict(stored)
        with business(tenant):
            one_at_a_time(tenant, SYNC_LOCK)
            again = File.objects.select_for_update().filter(pk=file_id).first()
            if again is not None:
                if not self._parts.store.exists(again.stored_as):
                    # The content was lost, for example in a restore, and the device sends it again.
                    File.objects.filter(pk=file_id).delete()
                else:
                    self._parts.store.delete(stored.stored_as)
                    return again
            row = File.objects.create(
                id=file_id,
                tenant_id=tenant,
                kind=kind,
                media_type=MEDIA[kind],
                delete_after=timezone.now() + timedelta(days=settings.voice_days_max) if kind == "voice" else None,
                **values,
            )
            file_arrived(tenant, file_id)
        return row

    # Downloads and removal

    def _remove(self, tenant: UUID, file_id: UUID) -> None:
        with business(tenant):
            remove_photo(tenant, file_id)

    def _find(self, tenant: UUID, file_id: UUID) -> File:
        with business(tenant):
            row = File.objects.filter(pk=file_id, gone_at=None).first()
        if row is None:
            raise Refused("not_found", "This does not exist.", 404)
        if not self._parts.store.exists(row.stored_as):
            raise Refused("file_missing", "This file is missing.", 410)
        return row

    async def _give(self, tenant: UUID, file_id: UUID) -> Response:
        row = await in_db(self._find, tenant, file_id)
        source = self._parts.store.read(tenant, row.pk, row.stored_as, bytes(row.key_sealed))
        try:
            first = await sync_to_async(lambda: next(source, b""), thread_sensitive=False)()
        except NotThere as reason:
            raise Refused("file_missing", "This file is missing.", 410) from reason

        async def body() -> AsyncIterator[bytes]:
            yield first
            async for piece in pieces_of(source):
                yield piece

        ending = {"voice": "m4a", "photo": "jpg", "pdf": "pdf"}[row.kind]
        headers = {
            "Content-Length": str(row.size),
            "Content-Disposition": f'attachment; filename="{row.pk}.{ending}"',
            "X-Content-SHA256": row.sha256,
        }
        return StreamingResponse(body(), headers=headers, media_type=row.media_type)

    async def everything(self, request: Request) -> Response:
        async def work(who: DeviceCaller) -> Response:
            made, headers = await make_export(self._parts, who.owner.tenant_id)
            return StreamingResponse(send_and_close(made), headers=headers, media_type="application/zip")

        return await self._guarded(request, work)
