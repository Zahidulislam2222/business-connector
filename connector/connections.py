"""A business's own HubSpot, Google Calendar and Stripe: connect, use, disconnect."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
import re
import time
from collections import defaultdict
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Any
from urllib.parse import urlencode
from uuid import UUID
from zoneinfo import ZoneInfo

from django.utils import timezone

from .accounts import Owner
from .crypto import Box, digest, new_token
from .data import business, in_db, record
from .models import BookingCalendar, Connection, ConnectState
from .providers.google import GoogleCalendar, make_calendar
from .providers.http import NAMES, AccessLost, NotAllowed, NotConnected, ProviderHttp, ProviderProblem
from .providers.hubspot import HubSpot
from .providers.stripe import Stripe
from .settings import Settings

log = logging.getLogger(__name__)
REFRESH_EARLY = 120
STATE_MINUTES = 10


def fresh(secret: dict[str, Any]) -> bool:
    """A Stripe key has no end; the others are renewed a little early."""
    return "expires_at" not in secret or secret["expires_at"] - REFRESH_EARLY > time.time()


class Connections:
    def __init__(self, box: Box, http: ProviderHttp, settings: Settings) -> None:
        self._box, self._http, self._settings = box, http, settings
        self._locks: defaultdict[tuple[UUID, str], asyncio.Lock] = defaultdict(asyncio.Lock)

    # Stored access

    def _load(self, tenant: UUID, provider: str) -> dict[str, Any]:
        with business(tenant):
            row = Connection.objects.filter(provider=provider).first()
        if row is None:
            raise NotConnected(provider)
        if row.status != Connection.Status.CONNECTED:
            raise AccessLost(provider)
        return self._box.open(bytes(row.sealed), f"{tenant}:{provider}")

    def _save(self, tenant: UUID, provider: str, secret: dict[str, Any], label: str) -> None:
        secret = {**secret, "link": new_token()}  # tells this connection from an earlier or later one
        with business(tenant):
            Connection.objects.update_or_create(
                tenant_id=tenant,
                provider=provider,
                defaults={
                    "status": Connection.Status.CONNECTED,
                    "sealed": self._box.seal(secret, f"{tenant}:{provider}"),
                    "label": label,
                    "connected_at": timezone.now(),
                },
            )
            record(tenant, "owner", f"Connected {NAMES[provider]}", "done")

    def _renewed(self, tenant: UUID, provider: str, secret: dict[str, Any]) -> None:
        with business(tenant):
            sealed = self._box.seal(secret, f"{tenant}:{provider}")
            Connection.objects.filter(provider=provider).update(sealed=sealed)

    def _lost(self, tenant: UUID, provider: str, link: str) -> None:
        """Only for the access that was refused; the owner may have connected again meanwhile."""
        with business(tenant):
            row = Connection.objects.select_for_update().filter(provider=provider, status="connected").first()
            if row and self._box.open(bytes(row.sealed), f"{tenant}:{provider}")["link"] == link:
                row.status = Connection.Status.NEEDS_RECONNECT
                row.save(update_fields=["status"])
                record(tenant, "system", f"{NAMES[provider]} stopped accepting access", "failed")

    def overview(self, tenant: UUID) -> dict[str, dict[str, Any]]:
        with business(tenant):
            found = {row.provider: {"status": row.status, "label": row.label} for row in Connection.objects.all()}
        return {p: found.get(p, {"status": "not_connected", "label": ""}) for p in NAMES}

    # Tokens

    async def _exchange(self, provider: str, fields: dict[str, str], *, once: bool) -> dict[str, Any]:
        if provider == "google":
            url, client, secret = (
                self._settings.google_exchange_url,
                self._settings.google_client_id,
                self._settings.google_client_secret,
            )
        else:
            url, client, secret = (
                self._settings.hubspot_exchange_url,
                self._settings.hubspot_client_id,
                self._settings.hubspot_client_secret,
            )
        send = self._http.change if once else self._http.read
        form = {**fields, "client_id": client, "client_secret": secret.get_secret_value()}
        try:
            answer = await send(provider, "POST", url, data=form)
        except ProviderProblem as problem:
            if type(problem) in {ProviderProblem, AccessLost}:  # 400 and 401: the access itself is refused
                raise AccessLost(provider) from problem
            raise
        if not answer.get("access_token"):
            raise AccessLost(provider)
        return answer

    async def _renew(self, tenant: UUID, provider: str) -> dict[str, Any]:
        async with self._locks[tenant, provider]:
            secret = await in_db(self._load, tenant, provider)  # somebody else may have renewed it meanwhile
            if fresh(secret):
                return secret
            fields = {"grant_type": "refresh_token", "refresh_token": secret["refresh_token"]}
            answer = await self._exchange(provider, fields, once=False)
            secret |= {
                "access_token": answer["access_token"],
                "refresh_token": answer.get("refresh_token") or secret["refresh_token"],
                "expires_at": time.time() + int(answer.get("expires_in", 0)),
            }
            await in_db(self._renewed, tenant, provider, secret)
            return secret

    @asynccontextmanager
    async def _access(self, tenant: UUID, provider: str) -> AsyncIterator[dict[str, Any]]:
        secret = await in_db(self._load, tenant, provider)
        try:
            yield secret if fresh(secret) else await self._renew(tenant, provider)
        except AccessLost:
            await in_db(self._lost, tenant, provider, secret["link"])
            raise

    @asynccontextmanager
    async def hubspot(self, tenant: UUID) -> AsyncIterator[HubSpot]:
        async with self._access(tenant, "hubspot") as secret:
            yield HubSpot(self._http, self._settings, secret["access_token"])

    @asynccontextmanager
    async def google(self, tenant: UUID, zone: ZoneInfo) -> AsyncIterator[GoogleCalendar]:
        async with self._access(tenant, "google") as secret:
            yield GoogleCalendar(self._http, self._settings, secret["access_token"], secret["calendar_id"], zone)

    @asynccontextmanager
    async def stripe(self, tenant: UUID) -> AsyncIterator[Stripe]:
        async with self._access(tenant, "stripe") as secret:
            yield Stripe(self._http, self._settings, secret["key"])

    # Connecting

    def key_prefixes(self, provider: str) -> tuple[str, ...]:
        """How a pasted key may start; empty when this tool is connected through its own sign-in page."""
        if provider == "stripe":
            return self._settings.stripe_key_prefixes
        if provider == "hubspot" and not self._settings.hubspot_client_id:
            return self._settings.hubspot_key_prefixes
        return ()

    def available(self, provider: str) -> bool:
        ids = {"google": self._settings.google_client_id, "hubspot": self._settings.hubspot_client_id}
        return bool(ids.get(provider, True))

    async def begin(self, owner: Owner, session: str, provider: str) -> str:
        state, verifier = new_token(), new_token()
        await in_db(
            ConnectState.objects.create,
            token_hash=digest(state),
            user_id=owner.user_id,
            session_hash=digest(session),
            provider=provider,
            verifier=verifier,
            expires_at=timezone.now() + timedelta(minutes=STATE_MINUTES),
        )
        shared = {"redirect_uri": self._settings.callback_url(provider), "state": state}
        if provider == "hubspot":
            fields = {"client_id": self._settings.hubspot_client_id, "scope": self._settings.hubspot_scope}
            return f"{self._settings.hubspot_authorize_url}?{urlencode({**shared, **fields})}"
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        fields = {
            "client_id": self._settings.google_client_id,
            "scope": self._settings.google_scope,
            "response_type": "code",
            "access_type": "offline",
            "prompt": "consent",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        return f"{self._settings.google_authorize_url}?{urlencode({**shared, **fields})}"

    @staticmethod
    def _use_state(owner: Owner, session: str, provider: str, state: str) -> str:
        rows = ConnectState.objects.filter(
            token_hash=digest(state),
            user_id=owner.user_id,
            session_hash=digest(session),
            provider=provider,
            expires_at__gt=timezone.now(),
        )
        row = rows.first()
        if row is None or not rows.delete()[0]:
            raise ProviderProblem(provider, "This connection attempt has expired. Please start again.")
        return row.verifier

    async def finish(self, owner: Owner, session: str, provider: str, state: str, code: str) -> None:
        verifier = await in_db(self._use_state, owner, session, provider, state)
        fields = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": self._settings.callback_url(provider),
        }
        if provider == "google":
            fields["code_verifier"] = verifier
        answer = await self._exchange(provider, fields, once=True)
        if not answer.get("refresh_token"):
            raise AccessLost(provider)
        secret: dict[str, Any] = {
            "access_token": answer["access_token"],
            "refresh_token": answer["refresh_token"],
            "expires_at": time.time() + int(answer.get("expires_in", 0)),
        }
        if provider == "google":
            if self._settings.google_scope not in str(answer.get("scope", "")).split():
                raise ProviderProblem(provider, "The calendar permission was not ticked. Please try again.")
            secret["calendar_id"] = await self._booking_calendar(owner, secret["access_token"])
            label = self._settings.google_calendar_name
        else:
            label = f"HubSpot account {int(answer.get('hub_id') or 0)}"
        async with self._locks[owner.tenant_id, provider]:  # a renewal of the earlier access must be over first
            await in_db(self._save, owner.tenant_id, provider, secret, label)

    @staticmethod
    def _known_calendar(tenant: UUID) -> str | None:
        with business(tenant):
            return BookingCalendar.objects.values_list("calendar_id", flat=True).first()

    @staticmethod
    def _keep_calendar(tenant: UUID, calendar_id: str) -> None:
        with business(tenant):
            BookingCalendar.objects.update_or_create(tenant_id=tenant, defaults={"calendar_id": calendar_id})

    async def _booking_calendar(self, owner: Owner, token: str) -> str:
        known = await in_db(self._known_calendar, owner.tenant_id)
        if known and await GoogleCalendar(self._http, self._settings, token, known, owner.zone).usable():
            return known
        made = await make_calendar(self._http, self._settings, token, owner.zone)
        await in_db(self._keep_calendar, owner.tenant_id, made)
        return made

    async def connect_with_key(self, owner: Owner, provider: str, key: str) -> None:
        key, prefixes = key.strip(), self.key_prefixes(provider)
        if not re.fullmatch(f"({'|'.join(map(re.escape, prefixes))})[A-Za-z0-9_-]{{16,250}}", key):
            kind = "Stripe test key" if provider == "stripe" else "HubSpot service key"
            raise ProviderProblem(provider, f"Only a {kind} is accepted. It starts with {' or '.join(prefixes)}")
        tool = Stripe if provider == "stripe" else HubSpot
        try:
            await tool(self._http, self._settings, key).check()
        except AccessLost as problem:
            message = f"{NAMES[provider]} did not accept this key. Check that you copied all of it."
            raise ProviderProblem(provider, message) from problem
        except NotAllowed as problem:
            message = f"This key is not allowed to read what is needed. Give it the access named below."
            raise ProviderProblem(provider, message) from problem
        if provider == "stripe":
            secret, label = {"key": key}, f"Test key ending in {key[-4:]}"
        else:
            secret, label = {"access_token": key}, f"Service key ending in {key[-4:]}"
        async with self._locks[owner.tenant_id, provider]:
            await in_db(self._save, owner.tenant_id, provider, secret, label)

    def _forget(self, tenant: UUID, provider: str) -> dict[str, Any] | None:
        with business(tenant):
            row = Connection.objects.select_for_update().filter(provider=provider).first()
            if row is None:
                return None
            row.delete()
            record(tenant, "owner", f"Disconnected {NAMES[provider]}", "done")
        return self._box.open(bytes(row.sealed), f"{tenant}:{provider}")

    async def disconnect(self, owner: Owner, provider: str) -> None:
        """Forget the access first, then ask Google to cancel it too."""
        async with self._locks[owner.tenant_id, provider]:
            secret = await in_db(self._forget, owner.tenant_id, provider)
        if secret and provider == "google":
            try:
                await self._http.read(
                    provider, "POST", self._settings.google_revoke_url, data={"token": secret["refresh_token"]}
                )
            except ProviderProblem as problem:
                log.info("google revoke not confirmed: %s", type(problem).__name__)
