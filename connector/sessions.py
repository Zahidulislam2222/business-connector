"""Django's database sessions, but the table holds only a hash of each key.

Someone who reads the table or a backup cannot use what they find to act as an owner.
"""

from __future__ import annotations

import hashlib
from collections.abc import Container
from typing import Any

from django.conf import settings
from django.contrib.sessions.backends.db import SessionStore as DbSessions
from django.contrib.sessions.base_session import AbstractBaseSession
from django.contrib.sessions.models import Session
from django.utils import timezone


def brings_session(cookies: Container[str]) -> bool:
    """A browser with a web sign-in sent this. Our own apps have no cookies."""
    return settings.SESSION_COOKIE_NAME in cookies


def hashed(key: str | None) -> str:
    return hashlib.sha256((key or "").encode()).hexdigest()[:40]


class SessionStore(DbSessions):
    def _get_session_from_db(self) -> Session | None:
        found = Session.objects.filter(
            session_key=hashed(self.session_key), expire_date__gt=timezone.now()
        ).first()
        if found is None:
            self._session_key = None
        return found

    async def _aget_session_from_db(self) -> Session | None:
        rows = Session.objects.filter(session_key=hashed(self.session_key), expire_date__gt=timezone.now())
        found = await rows.afirst()
        if found is None:
            self._session_key = None
        return found

    def exists(self, session_key: str) -> bool:
        return super().exists(hashed(session_key))

    async def aexists(self, session_key: str) -> bool:
        return await super().aexists(hashed(session_key))

    def create_model_instance(self, data: dict[str, Any]) -> AbstractBaseSession:
        row = super().create_model_instance(data)
        row.session_key = hashed(row.session_key)
        return row

    async def acreate_model_instance(self, data: dict[str, Any]) -> AbstractBaseSession:
        row = await super().acreate_model_instance(data)
        row.session_key = hashed(row.session_key)
        return row

    def delete(self, session_key: str | None = None) -> None:
        key = session_key or self.session_key
        if key:
            Session.objects.filter(session_key=hashed(key)).delete()

    async def adelete(self, session_key: str | None = None) -> None:
        key = session_key or self.session_key
        if key:
            await Session.objects.filter(session_key=hashed(key)).adelete()
