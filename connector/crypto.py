"""Encryption for stored provider access, and hashes for tokens we hand out."""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

NONCE_BYTES = 12
KEY_BYTES = 32


def new_token() -> str:
    return secrets.token_urlsafe(32)


def digest(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


class CannotOpen(Exception):
    """The value was sealed with a key that is gone, or it was changed or moved."""


class Box:
    """AES-256-GCM. The context (business, purpose) is checked when opening, so a stored value copied
    to another business cannot be opened there."""

    def __init__(self, keys: str) -> None:
        self._keys: dict[str, AESGCM] = {}
        for item in filter(None, (part.strip() for part in keys.split(","))):
            name, _, encoded = item.partition(":")
            raw = base64.b64decode(encoded, validate=True)
            if not name.isalnum() or len(raw) != KEY_BYTES or name in self._keys:
                raise ValueError("encryption_keys must be unique id:base64(32 bytes) items")
            self._keys[name] = AESGCM(raw)
        if not self._keys:
            raise ValueError("encryption_keys is empty")
        self._current = next(iter(self._keys))

    def seal(self, value: dict[str, Any], context: str) -> bytes:
        nonce = secrets.token_bytes(NONCE_BYTES)
        header = self._current.encode() + b":"
        body = self._keys[self._current].encrypt(nonce, json.dumps(value).encode(), header + context.encode())
        return header + nonce + body

    def open(self, sealed: bytes, context: str) -> dict[str, Any]:
        name, _, rest = bytes(sealed).partition(b":")
        key = self._keys.get(name.decode(errors="replace"))
        if key is None:
            raise CannotOpen("sealed with a key that is not configured")
        try:
            plain = key.decrypt(rest[:NONCE_BYTES], rest[NONCE_BYTES:], name + b":" + context.encode())
        except (InvalidTag, ValueError) as problem:
            raise CannotOpen("changed, or sealed for another place") from problem
        value: dict[str, Any] = json.loads(plain)
        return value
