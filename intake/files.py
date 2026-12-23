"""The private file store: checked, encrypted, written once, under random names.

Each file has its own key. The key is sealed with the app's keys in the database, so someone who reads only the
disk, or a copy of it, finds nothing readable. The content is encrypted in pieces, so memory stays small.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import re
import secrets
import struct
import tempfile
import warnings
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import IO
from uuid import UUID

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from PIL import Image

from connector.crypto import Box
from connector.settings import Settings
from paperwork.records import Refused

PIECE = 64 * 1024
SMALL = 64 * 1024  # room for what an audio file holds beside the sound
TAG = 16
GPS_IFD = 0x8825
NAME = re.compile(r"[0-9a-f]{40}")
MEDIA = {"photo": "image/jpeg", "voice": "audio/mp4", "pdf": "application/pdf"}


@dataclass(frozen=True)
class Stored:
    stored_as: str
    key_sealed: bytes
    size: int
    sha256: str
    seconds: int | None


class NotThere(Exception):
    """The file is missing or was changed on the disk."""


class Store:
    def __init__(self, box: Box, settings: Settings) -> None:
        self._box, self._settings, self.folder = box, settings, settings.files_dir
        self._checking = asyncio.Semaphore(settings.uploads_checked_at_once)

    def _path(self, name: str) -> Path:
        if not NAME.fullmatch(name):
            raise NotThere(name)
        return self.folder / name[:2] / name

    def room_left(self) -> bool:
        self.folder.mkdir(parents=True, exist_ok=True)
        usage = os.statvfs(self.folder) if hasattr(os, "statvfs") else None
        if usage is not None:
            return bool(usage.f_bavail * usage.f_frsize > self._settings.files_free_bytes_min)
        import shutil

        return shutil.disk_usage(self.folder).free > self._settings.files_free_bytes_min

    # Receiving

    async def receive(
        self, tenant: UUID, file_id: UUID, kind: str, sha256: str, stream: AsyncIterator[bytes]
    ) -> Stored:
        """Take an upload piece by piece, check it, and put it in place only when everything is right. Receiving
        may be slow and needs no memory; checking is quick and needs some, so only few are checked at once."""
        limit = {"voice": self._settings.voice_max_bytes, "photo": self._settings.photo_max_bytes}[kind]
        self.folder.mkdir(parents=True, exist_ok=True)
        # An unnamed file: it is gone by itself if the upload stops half way or the app is killed.
        with tempfile.TemporaryFile(dir=self.folder) as raw:
            size, digest = 0, hashlib.sha256()
            async for piece in stream:
                size += len(piece)
                if size > limit:
                    raise Refused("too_large", "This file is too large.", 413)
                digest.update(piece)
                raw.write(piece)
            if digest.hexdigest() != sha256:
                raise Refused("broken_upload", "The file did not arrive whole. Send it again.", 422)
            from asgiref.sync import sync_to_async

            async with self._checking:
                return await sync_to_async(self._check_and_keep, thread_sensitive=False)(
                    tenant, file_id, kind, sha256, size, raw
                )

    def _check_and_keep(
        self, tenant: UUID, file_id: UUID, kind: str, sha256: str, size: int, raw: IO[bytes]
    ) -> Stored:
        raw.seek(0)
        seconds = None
        if kind == "photo":
            check_photo(raw, self._settings.photo_max_pixels)
        else:
            seconds = voice_seconds(raw, size)
            if seconds is None:
                raise Refused("wrong_type", "This is not a voice file this service can read.", 415)
            if seconds > self._settings.voice_max_seconds:
                raise Refused("too_long", "This voice note is too long.", 413)
            if size > SMALL + max(seconds, 1) * self._settings.voice_kbit_most * 125:
                raise Refused("wrong_type", "This voice file does not say its real length.", 415)
        raw.seek(0)
        return self._keep(tenant, file_id, sha256, size, seconds, iter(lambda: raw.read(PIECE), b""))

    def keep(self, tenant: UUID, file_id: UUID, content: bytes) -> Stored:
        """Store something this service made itself, such as a PDF."""
        pieces = (content[at : at + PIECE] for at in range(0, len(content), PIECE))
        return self._keep(tenant, file_id, hashlib.sha256(content).hexdigest(), len(content), None, pieces)

    def _keep(
        self, tenant: UUID, file_id: UUID, sha256: str, size: int, seconds: int | None, pieces: Iterator[bytes]
    ) -> Stored:
        key, name = secrets.token_bytes(32), secrets.token_hex(20)
        path = self._path(name)
        path.parent.mkdir(exist_ok=True)
        cipher, part = AESGCM(key), path.with_suffix(".part")
        try:
            with open(part, "xb") as out:
                for number, (piece, last) in enumerate(with_last(pieces)):
                    out.write(cipher.encrypt(struct.pack(">IQ", int(last), number), piece, name.encode()))
                out.flush()
                os.fsync(out.fileno())
            part.replace(path)
        finally:
            part.unlink(missing_ok=True)
        sealed = self._box.seal({"key": key.hex()}, f"file:{tenant}:{file_id}")
        return Stored(name, sealed, size, sha256, seconds)

    # Giving back

    def read(self, tenant: UUID, file_id: UUID, stored_as: str, key_sealed: bytes) -> Iterator[bytes]:
        key = bytes.fromhex(self._box.open(bytes(key_sealed), f"file:{tenant}:{file_id}")["key"])
        cipher = AESGCM(key)
        try:
            with open(self._path(stored_as), "rb") as file:
                left = os.fstat(file.fileno()).st_size
                number = 0
                while left > 0:
                    piece = file.read(PIECE + TAG)
                    left -= len(piece)
                    yield cipher.decrypt(struct.pack(">IQ", int(left == 0), number), piece, stored_as.encode())
                    number += 1
        except (FileNotFoundError, InvalidTag) as problem:
            raise NotThere(stored_as) from problem

    def whole(self, tenant: UUID, file_id: UUID, stored_as: str, key_sealed: bytes) -> bytes:
        return b"".join(self.read(tenant, file_id, stored_as, key_sealed))

    def exists(self, stored_as: str) -> bool:
        return self._path(stored_as).is_file()

    def delete(self, stored_as: str) -> None:
        self._path(stored_as).unlink(missing_ok=True)

    def names(self) -> Iterator[tuple[str, float]]:
        """Every stored name with its time, to find files without a row."""
        for path in self.folder.glob("[0-9a-f][0-9a-f]/*"):
            if NAME.fullmatch(path.name):
                yield path.name, path.stat().st_mtime


def with_last(pieces: Iterator[bytes]) -> Iterator[tuple[bytes, bool]]:
    """Each piece, and whether it is the last. A file cut short then no longer opens."""
    before = next(pieces, b"")
    for piece in pieces:
        yield before, False
        before = piece
    yield before, True


# Checking what arrives


def in_one_scan(raw: IO[bytes]) -> bool:
    """True for a plain JPEG whose first scan holds all colours. Any other kind (progressive, or one scan for each
    colour) has to be held in full to be read. The apps never make one."""
    raw.seek(2)
    colours = 0
    while True:
        lead = raw.read(1)
        if lead != b"\xff":
            return False
        kind = raw.read(1)
        while kind == b"\xff":
            kind = raw.read(1)
        size = int.from_bytes(raw.read(2))
        if not kind or size < 2:
            return False
        code = kind[0]
        if 0xC0 <= code <= 0xCF and code not in (0xC4, 0xC8, 0xCC):
            if code not in (0xC0, 0xC1):
                return False
            head = raw.read(6)  # depth, height, width, number of colours
            if len(head) < 6:
                return False
            colours = head[5]
            raw.seek(size - 8, 1)
        elif code == 0xDA:
            return colours > 0 and raw.read(1) == bytes([colours])
        else:
            raw.seek(size - 2, 1)


def check_photo(raw: IO[bytes], max_pixels: int) -> None:
    if raw.read(3) != b"\xff\xd8\xff":
        raise Refused("wrong_type", "Only JPEG photos are accepted.", 415)
    if not in_one_scan(raw):
        raise Refused("wrong_type", "Save this photo as a plain JPEG first.", 415)
    raw.seek(0)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            with Image.open(raw, formats=["JPEG"]) as image:
                wide, high = image.size
                located = bool(image.getexif().get_ifd(GPS_IFD))
                more = image.info.get("xmp") or b""
                if wide * high > max_pixels:
                    raise Refused("too_large", "This photo has too many pixels.", 413)
                image.draft("RGB", (64, 64))
                image.load()  # a broken picture fails here
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as problem:
        raise Refused("wrong_type", "This photo cannot be read.", 415) from problem
    if isinstance(more, str):
        more = more.encode()
    if located or b"GPSLatitude" in more:
        raise Refused("photo_has_location", "This photo still says where it was taken.", 422)


def boxes(raw: IO[bytes], start: int, end: int) -> Iterator[tuple[bytes, int, int]]:
    """The parts of an MP4 file: name, and where the content begins and ends."""
    while start + 8 <= end:
        raw.seek(start)
        size, name = struct.unpack(">I4s", raw.read(8))
        head = 8
        if size == 1:
            size, head = struct.unpack(">Q", raw.read(8))[0], 16
        elif size == 0:
            size = end - start
        if size < head or start + size > end:
            return
        yield name, start + head, start + size
        start += size


def voice_seconds(raw: IO[bytes], size: int) -> int | None:
    """The length that an MP4 audio file states in its header, or None when it is not such a file."""
    raw.seek(4)
    if raw.read(4) != b"ftyp":
        return None
    try:
        for name, begin, end in boxes(raw, 0, size):
            if name != b"moov":
                continue
            for inner, at, _ in boxes(raw, begin, end):
                if inner == b"mvhd":
                    raw.seek(at)
                    long = raw.read(1) == b"\x01"
                    raw.seek(at + (20 if long else 12))
                    scale, length = struct.unpack(">IQ" if long else ">II", raw.read(12 if long else 8))
                    return -(-length // scale) if scale else None
    except struct.error:
        return None
    return None
