"""Owners: invitation, and sign-in with password and authenticator code. Sessions are Django's."""

from __future__ import annotations

import hmac
import threading
import time
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import pyotp
from asgiref.sync import sync_to_async
from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.db.models import Case, F, Q, Value, When
from django.utils import timezone

from .crypto import Box, digest, new_token
from .data import business, record
from .models import ClaudeToken, Grant, Invite, Tenant, User
from .settings import Settings

CODE_SECONDS = 30
HASHES_AT_ONCE = 2  # each needs about 100 MB for a moment


@dataclass(frozen=True)
class Owner:
    user_id: UUID
    tenant_id: UUID
    email: str
    business: str
    zone: ZoneInfo


@dataclass(frozen=True)
class OpenInvite:
    user: User
    secret: str
    sealed: bytes


class OwnerBackend(ModelBackend):
    """Tells Django who a session belongs to. Signing in only happens in Accounts.sign_in, with the code."""

    def authenticate(self, request: Any, username: Any = None, password: Any = None, **more: Any) -> None:
        return None

    def get_user(self, user_id: Any) -> User | None:
        return User.objects.select_related("tenant").filter(pk=user_id).first()

    async def aget_user(self, user_id: Any) -> User | None:
        return await sync_to_async(self.get_user)(user_id)


def owner_of(user: User) -> Owner:
    return Owner(user.pk, user.tenant_id, user.email, user.tenant.name, ZoneInfo(user.tenant.timezone))


def matching_step(secret: str, code: str, now: float) -> int | None:
    """The 30-second step this code belongs to, allowing one step of clock difference."""
    totp = pyotp.TOTP(secret)
    current = int(now) // CODE_SECONDS
    given = code.replace(" ", "").encode()
    for step in (current, current - 1, current + 1):
        if hmac.compare_digest(totp.at(step * CODE_SECONDS).encode(), given):
            return step
    return None


class Accounts:
    def __init__(self, box: Box, settings: Settings) -> None:
        self._box, self._settings = box, settings
        self._slots = threading.Semaphore(HASHES_AT_ONCE)
        self._nobody = ""

    def _secret(self, user: User, sealed: bytes | memoryview) -> str:
        return str(self._box.open(bytes(sealed), f"totp:{user.pk}")["secret"])

    def _matches(self, user: User | None, password: str) -> bool:
        connection.close()  # hashing is slow, and may wait for its turn: others can use the connection meanwhile
        with self._slots:
            # An unknown address costs the same time as a known one.
            self._nobody = self._nobody or make_password(new_token())
            right = check_password(password, user.password if user and user.password else self._nobody)
        return right and user is not None

    @transaction.atomic
    def invite(self, business_name: str, email: str, zone: str) -> str:
        """Make a business with its owner, or a fresh link for an owner who lost access."""
        ZoneInfo(zone)
        email, token = email.strip().lower(), new_token()
        user = User.objects.filter(email=email).first()
        if user is None:
            tenant = Tenant.objects.create(name=business_name, timezone=zone)
            user = User(tenant=tenant, email=email)
            user.set_unusable_password()
            user.save()
        now = timezone.now()
        Invite.objects.filter(user=user, used_at=None).update(used_at=now)
        Invite.objects.create(
            token_hash=digest(token),
            user=user,
            totp_sealed=self._box.seal({"secret": pyotp.random_base32()}, f"totp:{user.pk}"),
            expires_at=now + timedelta(hours=self._settings.invite_hours),
        )
        return token

    def open_invite(self, token: str) -> OpenInvite | None:
        found = (
            Invite.objects.select_related("user__tenant")
            .filter(token_hash=digest(token), used_at=None, expires_at__gt=timezone.now())
            .first()
        )
        if found is None:
            return None
        return OpenInvite(found.user, self._secret(found.user, found.totp_sealed), bytes(found.totp_sealed))

    def accept_invite(self, token: str, password: str, code: str) -> str:
        """Returns a message when something is wrong, otherwise an empty text."""
        gone = "This link has expired or was already used."
        invite = self.open_invite(token)
        if invite is None:
            return gone
        try:
            validate_password(password, invite.user)
        except ValidationError as problem:
            return " ".join(problem.messages)
        step = matching_step(invite.secret, code, time.time())
        if step is None:
            return "The 6-digit code is not right. Check the time on your phone and try the newest code."
        connection.close()
        with self._slots:
            hashed = make_password(password)
        with business(invite.user.tenant_id):
            now = timezone.now()
            used = Invite.objects.filter(token_hash=digest(token), used_at=None, expires_at__gt=now)
            if used.update(used_at=now) != 1:
                return gone
            # A new password hash also ends every older session of this owner (Django's session check).
            User.objects.filter(pk=invite.user.pk).update(
                password=hashed, totp_sealed=invite.sealed, totp_last_step=step, failed_logins=0, locked_until=None
            )
            # This may be an owner who lost a device, so Claude's earlier access ends too.
            ClaudeToken.objects.filter(grant__user=invite.user).delete()
            Grant.objects.filter(user=invite.user, revoked_at=None).update(revoked_at=now)
            record(invite.user.tenant_id, "owner", "Set a new password and code", "done")
        return ""

    def sign_in(self, email: str, password: str, code: str) -> User | None:
        """The owner, or None for every kind of failure so nothing is given away."""
        user = User.objects.select_related("tenant").filter(email=email.strip().lower()).first()
        right = self._matches(user, password)
        if user is None or user.totp_sealed is None:
            return None
        step = matching_step(self._secret(user, user.totp_sealed), code, time.time()) if right else None
        now = timezone.now()
        row = User.objects.filter(pk=user.pk)
        with business(user.tenant_id):
            open_now = row.filter(Q(locked_until=None) | Q(locked_until__lte=now))
            if step is not None and open_now.filter(totp_last_step__lt=step).update(
                totp_last_step=step, failed_logins=0, locked_until=None
            ):
                record(user.tenant_id, "owner", "Signed in", "done")
                return user
            last_try = Q(failed_logins__gte=self._settings.failed_logins_before_lock - 1)
            pause = now + timedelta(minutes=self._settings.lock_minutes)
            open_now.update(
                failed_logins=Case(When(last_try, then=Value(0)), default=F("failed_logins") + 1),
                locked_until=Case(When(last_try, then=Value(pause)), default=F("locked_until")),
            )
            record(user.tenant_id, "owner", "Tried to sign in", "refused")
        return None
