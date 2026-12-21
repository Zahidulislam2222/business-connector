"""OAuth for Claude. The MCP library runs the protocol; this file stores and checks what it needs."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from django.contrib.sessions.models import Session
from django.db import transaction
from django.db.models import Exists, OuterRef
from django.utils import timezone
from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    OAuthAuthorizationServerProvider,
    RefreshToken,
    RegistrationError,
    TokenError,
    construct_redirect_uri,
)
from mcp.shared.auth import InvalidRedirectUriError, OAuthClientInformationFull, OAuthToken
from pydantic import AnyUrl

from .accounts import Owner
from .clean import one_line
from .crypto import Box, CannotOpen, digest, new_token
from .data import business, in_db, record
from .models import ClaudeClient, ClaudeCode, ClaudeRequest, ClaudeToken, ConnectState, Grant, Invite
from .settings import Settings

READ, REQUEST = "business.read", "business.request"
SCOPES = [READ, REQUEST]
LOOPBACK = {"localhost", "127.0.0.1"}
MAX_REDIRECTS = 5


def is_loopback(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme == "http" and parts.hostname in LOOPBACK and not parts.username


class Client(OAuthClientInformationFull):
    def validate_redirect_uri(self, redirect_uri: AnyUrl | None) -> AnyUrl:
        """Programs on the owner's own computer use a new port each time (RFC 8252 section 7.3)."""
        try:
            return super().validate_redirect_uri(redirect_uri)
        except InvalidRedirectUriError:
            if redirect_uri is not None and is_loopback(str(redirect_uri)):
                wanted = urlsplit(str(redirect_uri))
                for saved in map(str, self.redirect_uris or []):
                    parts = urlsplit(saved)
                    same = (parts.hostname, parts.path, parts.query) == (
                        wanted.hostname,
                        wanted.path,
                        wanted.query,
                    )
                    if is_loopback(saved) and same:
                        return redirect_uri
            raise


class Code(AuthorizationCode):
    grant_id: UUID


class Refresh(RefreshToken):
    grant_id: UUID


class ClaudeAccess(OAuthAuthorizationServerProvider[Code, Refresh, AccessToken]):
    """The library calls the async methods. Each one runs its database part in a thread."""

    def __init__(self, box: Box, settings: Settings) -> None:
        self._box, self._settings = box, settings

    # Clients

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        urls = [str(url) for url in client_info.redirect_uris or []]
        allowed = self._settings.claude_redirect_urls
        loopback = self._settings.allow_loopback_clients
        if len(urls) > MAX_REDIRECTS or not all(u in allowed or (loopback and is_loopback(u)) for u in urls):
            raise RegistrationError("invalid_redirect_uri", "Only Claude can connect here.")
        place = f"client:{client_info.client_id}"
        sealed = self._box.seal(client_info.model_dump(mode="json"), place)
        await in_db(ClaudeClient.objects.create, client_id=client_info.client_id, sealed=sealed)

    def client(self, client_id: str) -> Client | None:
        found = ClaudeClient.objects.filter(client_id=client_id[:200])
        if not found.update(last_used=timezone.now()):
            return None
        try:
            return Client.model_validate(self._box.open(bytes(found.get().sealed), f"client:{client_id}"))
        except CannotOpen:
            return None  # Claude is told the client is unknown and registers again

    async def get_client(self, client_id: str) -> Client | None:
        return await in_db(self.client, client_id)

    # The owner's decision

    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        resource = (params.resource or self._settings.mcp_url).rstrip("/")
        if resource != self._settings.mcp_url:
            raise AuthorizeError("invalid_target", "Unknown resource.")
        token = new_token()
        await in_db(
            ClaudeRequest.objects.create,
            token_hash=digest(token),
            client_id=client.client_id,
            params={**params.model_dump(mode="json"), "resource": resource},
            expires_at=timezone.now() + timedelta(minutes=self._settings.login_request_minutes),
        )
        return f"{self._settings.public_url}/allow?request={token}"

    def waiting(self, token: str) -> dict[str, Any] | None:
        """What the permission page shows."""
        row = ClaudeRequest.objects.filter(token_hash=digest(token), expires_at__gt=timezone.now()).first()
        client = self.client(row.client_id) if row else None
        if row is None or client is None:
            return None
        redirect = str(row.params["redirect_uri"])
        return {
            "client_name": one_line(client.client_name, 80) or "Claude",
            "host": urlsplit(redirect).hostname,
            "loopback": is_loopback(redirect),
            "can_request": REQUEST in (row.params["scopes"] or SCOPES),
        }

    def decide(self, owner: Owner, token: str, *, allow: bool, may_request: bool) -> str | None:
        """Use the request once and return the address that takes the owner back to Claude."""
        shown = self.waiting(token)
        with business(owner.tenant_id):
            row = (
                ClaudeRequest.objects.select_for_update()
                .filter(token_hash=digest(token), expires_at__gt=timezone.now())
                .first()
            )
            if row is None or shown is None:
                return None
            row.delete()
            params = AuthorizationParams.model_validate(row.params)
            back = str(params.redirect_uri)
            if not allow:
                record(owner.tenant_id, "owner", "Refused access for Claude", "refused")
                return construct_redirect_uri(back, error="access_denied", state=params.state)
            wanted = params.scopes or SCOPES
            scopes = [s for s in SCOPES if s in wanted and (s == READ or may_request)]
            grant = Grant.objects.create(
                tenant_id=owner.tenant_id,
                user_id=owner.user_id,
                client_id=row.client_id,
                client_name=shown["client_name"],
                scopes=scopes,
            )
            code = new_token()
            ClaudeCode.objects.create(
                token_hash=digest(code),
                grant=grant,
                data={
                    "scopes": scopes,
                    "client_id": row.client_id,
                    "code_challenge": params.code_challenge,
                    "redirect_uri": back,
                    "redirect_uri_provided_explicitly": params.redirect_uri_provided_explicitly,
                    "resource": params.resource,
                    "subject": str(owner.user_id),
                },
                expires_at=timezone.now() + timedelta(seconds=self._settings.authorization_code_seconds),
            )
            record(owner.tenant_id, "owner", "Allowed access for Claude", "done", {"may": ", ".join(scopes)})
        return construct_redirect_uri(back, code=code, state=params.state)

    # Codes and tokens

    @staticmethod
    def _end(grant_id: UUID) -> None:
        Grant.objects.filter(pk=grant_id, revoked_at=None).update(revoked_at=timezone.now())
        ClaudeToken.objects.filter(grant_id=grant_id).delete()

    def _issue(self, grant_id: UUID, scopes: list[str], resource: str | None) -> OAuthToken:
        access, refresh, now = new_token(), new_token(), timezone.now()
        access_life = timedelta(minutes=self._settings.access_token_minutes)
        refresh_life = timedelta(days=self._settings.refresh_token_days)
        kinds = ClaudeToken.Kind
        for token, kind, life in ((access, kinds.ACCESS, access_life), (refresh, kinds.REFRESH, refresh_life)):
            ClaudeToken.objects.create(
                token_hash=digest(token),
                grant_id=grant_id,
                kind=kind,
                scopes=scopes,
                resource=resource or self._settings.mcp_url,
                expires_at=now + life,
            )
        return OAuthToken(
            access_token=access,
            refresh_token=refresh,
            expires_in=int(access_life.total_seconds()),
            scope=" ".join(scopes),
        )

    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> Code | None:
        row = await in_db(ClaudeCode.objects.filter(token_hash=digest(authorization_code)).first)
        if row is None:
            return None
        return Code.model_validate(
            {
                **row.data,
                "code": authorization_code,
                "grant_id": row.grant_id,
                "expires_at": row.expires_at.timestamp(),
            }
        )

    @transaction.atomic
    def _swap_code(self, code: Code) -> OAuthToken | None:
        fresh = ClaudeCode.objects.filter(token_hash=digest(code.code), used_at=None)
        if fresh.update(used_at=timezone.now()) == 1:
            return self._issue(code.grant_id, code.scopes, code.resource)
        self._end(code.grant_id)  # a code used twice may be stolen
        return None

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: Code
    ) -> OAuthToken:
        tokens = await in_db(self._swap_code, authorization_code)
        if tokens is None:
            raise TokenError("invalid_grant", "authorization code was already used")
        return tokens

    def _token(self, token: str, kind: ClaudeToken.Kind) -> ClaudeToken | None:
        rows = ClaudeToken.objects.select_related("grant__tenant")
        return rows.filter(token_hash=digest(token), kind=kind, grant__revoked_at=None).first()

    async def load_refresh_token(self, client: OAuthClientInformationFull, refresh_token: str) -> Refresh | None:
        row = await in_db(self._token, refresh_token, ClaudeToken.Kind.REFRESH)
        if row is None:
            return None
        return Refresh(
            token=refresh_token,
            client_id=row.grant.client_id,
            scopes=row.scopes,
            expires_at=int(row.expires_at.timestamp()),
            resource=row.resource,
            subject=str(row.grant.user_id),
            grant_id=row.grant_id,
        )

    @transaction.atomic
    def _swap_refresh(self, old: Refresh, scopes: list[str]) -> OAuthToken | None:
        now, same = timezone.now(), ClaudeToken.objects.filter(token_hash=digest(old.token))
        if same.filter(used_at=None).update(used_at=now) == 1:
            return self._issue(old.grant_id, scopes, old.resource)
        if same.filter(used_at__lt=now - timedelta(seconds=self._settings.refresh_reuse_grace)).exists():
            self._end(old.grant_id)  # an old key came back: someone else may hold a copy, so end this access
        return None

    async def exchange_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: Refresh, scopes: list[str]
    ) -> OAuthToken:
        tokens = await in_db(self._swap_refresh, refresh_token, scopes)
        if tokens is None:
            raise TokenError("invalid_grant", "refresh token was already used")
        return tokens

    def _access(self, token: str) -> ClaudeToken | None:
        row, now = self._token(token, ClaudeToken.Kind.ACCESS), timezone.now()
        if row is None or row.expires_at <= now:
            return None
        if row.grant.last_used is None or row.grant.last_used < now - timedelta(minutes=1):
            Grant.objects.filter(pk=row.grant_id).update(last_used=now)
        return row

    async def load_access_token(self, token: str) -> AccessToken | None:
        row = await in_db(self._access, token)
        if row is None:
            return None
        return AccessToken(
            token=token,
            client_id=row.grant.client_id,
            scopes=row.scopes,
            expires_at=int(row.expires_at.timestamp()),
            resource=row.resource,
            subject=str(row.grant.user_id),
            claims={
                "iss": self._settings.public_url,
                "tenant": str(row.grant.tenant_id),
                "grant": str(row.grant_id),
                "timezone": row.grant.tenant.timezone,
                "business": row.grant.tenant.name,
            },
        )

    @transaction.atomic
    def _revoke(self, token: str) -> None:
        row = ClaudeToken.objects.filter(token_hash=digest(token)).first()
        if row:
            self._end(row.grant_id)

    async def revoke_token(self, token: AccessToken | Refresh) -> None:
        await in_db(self._revoke, token.token)

    # The owner's view

    def allowed(self, owner: Owner) -> list[Grant]:
        alive = ClaudeToken.objects.filter(grant=OuterRef("pk"), expires_at__gt=timezone.now())
        grants = Grant.objects.filter(Exists(alive), tenant_id=owner.tenant_id, revoked_at=None)
        return list(grants.order_by("-created_at"))

    def stop(self, owner: Owner, grant_id: UUID) -> None:
        with business(owner.tenant_id):
            if Grant.objects.filter(pk=grant_id, tenant_id=owner.tenant_id, revoked_at=None).exists():
                self._end(grant_id)
                record(owner.tenant_id, "owner", "Removed access for Claude", "done")

    def tidy(self) -> None:
        now = timezone.now()
        for table in (ClaudeRequest, ClaudeToken, ConnectState):
            table.objects.filter(expires_at__lt=now).delete()
        ClaudeCode.objects.filter(expires_at__lt=now - timedelta(days=1)).delete()
        Invite.objects.filter(expires_at__lt=now - timedelta(days=30)).delete()
        Session.objects.filter(expire_date__lt=now).delete()
        unused = now - timedelta(days=self._settings.unused_client_days)
        ClaudeClient.objects.filter(last_used__lt=unused, grant=None).delete()
