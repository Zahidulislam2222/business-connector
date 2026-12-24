"""Sign-in for our own apps: OAuth 2.0 with PKCE in the system browser, and tokens tied to a key on the device.

Every request carries a proof signed with the device's key (DPoP, RFC 9449), so a stolen token alone is useless
and a renewal can be repeated when its answer was lost. A second key, made at sign-in and usable only after the
device's unlock, signs each approval.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import re
import secrets
import time
from collections import OrderedDict
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from urllib.parse import urlencode, urlsplit
from uuid import UUID

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.serialization import load_der_public_key
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from connector.accounts import Owner, owner_of
from connector.clean import one_line
from connector.crypto import Box, digest, new_token
from connector.data import business, record
from connector.models import User
from connector.settings import AppClient, Settings
from paperwork.leaving import end_all_access
from paperwork.models import RemovalRequest

from .models import AppCode, AppRequest, AppToken, Device, RecoveryCode, SecondContact

SCHEME = "DPoP"  # RFC 9449: the kind of the access tokens
CHALLENGE = re.compile(r"[A-Za-z0-9_-]{43}")
VERIFIER = re.compile(r"[A-Za-z0-9._~-]{43,128}")
STATE = re.compile(r"[\x20-\x7e]{8,200}")
JTI = re.compile(r"[A-Za-z0-9_-]{16,80}")
SEEN_MAX = 200_000
APPROVAL_START = "business-connector approval v1"


class NotAllowed(Exception):
    """The code goes to the app; it never says which part of a secret was wrong."""

    def __init__(self, code: str, status: int = 401) -> None:
        super().__init__(code)
        self.code, self.status = code, status


def b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode().rstrip("=")


def unb64(text: str) -> bytes:
    try:
        return base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=True)
    except (binascii.Error, ValueError) as problem:
        raise NotAllowed("bad_proof") from problem


# Proof that a request comes from the device


def thumbprint(key: dict[str, Any]) -> str:
    """RFC 7638: the hash of the public key's required members in a fixed order."""
    text = json.dumps({n: key[n] for n in ("crv", "kty", "x", "y")}, separators=(",", ":"), sort_keys=True)
    return b64(hashlib.sha256(text.encode()).digest())


class Proofs:
    """Checks the signed proof of each request and remembers its id, so that a copied proof works once."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._seen: OrderedDict[str, float] = OrderedDict()

    def check(self, proof: str, method: str, url: str, token: str | None) -> str:
        """The thumbprint of the key that signed this proof."""
        if len(proof) > 2_000 or proof.count(".") != 2:
            raise NotAllowed("bad_proof")
        head_text, body_text, signature_text = proof.split(".")
        try:
            head, body = json.loads(unb64(head_text)), json.loads(unb64(body_text))
            key = head["jwk"]
            right_kind = (head["typ"], head["alg"], key["kty"], key["crv"]) == ("dpop+jwt", "ES256", "EC", "P-256")
            if not right_kind or "d" in key:
                raise NotAllowed("bad_proof")
            x, y = unb64(key["x"]), unb64(key["y"])
            if len(x) != 32 or len(y) != 32:
                raise NotAllowed("bad_proof")
            public = ec.EllipticCurvePublicNumbers(
                int.from_bytes(x), int.from_bytes(y), ec.SECP256R1()
            ).public_key()
            raw = unb64(signature_text)
            if len(raw) != 64:
                raise NotAllowed("bad_proof")
            signature = encode_dss_signature(int.from_bytes(raw[:32]), int.from_bytes(raw[32:]))
            public.verify(signature, f"{head_text}.{body_text}".encode(), ec.ECDSA(hashes.SHA256()))
            jti, made_at = str(body["jti"]), float(body["iat"])
            right_place = body["htm"] == method and body["htu"] == url
            right_token = token is None or hmac.compare_digest(
                str(body["ath"]), b64(hashlib.sha256(token.encode()).digest())
            )
        except NotAllowed:
            raise
        except (InvalidSignature, KeyError, TypeError, ValueError, OverflowError, RecursionError) as problem:
            raise NotAllowed("bad_proof") from problem
        if not right_place or not right_token or not JTI.fullmatch(jti):
            raise NotAllowed("bad_proof")
        now = time.time()
        if not abs(now - made_at) <= self._settings.proof_seconds:
            raise NotAllowed("clock_is_off")  # the answer carries the server's time, and the app corrects itself
        print_ = thumbprint(key)
        self._once(f"{print_}:{jti}", now)
        return print_

    def _once(self, name: str, now: float) -> None:
        while self._seen and next(iter(self._seen.values())) < now - 2 * self._settings.proof_seconds:
            self._seen.popitem(last=False)
        if name in self._seen:
            raise NotAllowed("bad_proof")
        self._seen[name] = now
        while len(self._seen) > SEEN_MAX:
            self._seen.popitem(last=False)


# Proof that the owner approved exactly this


def approval_text(command: str, target: str, fingerprint: str, key: str) -> bytes:
    return "\n".join([APPROVAL_START, command, target, fingerprint, key]).encode()


def read_approval_key(text: str) -> bytes:
    """A P-256 key (Android, iPhone) or an RSA key of 2048 bits or more (Windows Hello), as a public key in DER."""
    raw = unb64(text)
    try:
        key = load_der_public_key(raw)
    except (ValueError, TypeError) as problem:
        raise NotAllowed("bad_key", 400) from problem
    good = (isinstance(key, ec.EllipticCurvePublicKey) and isinstance(key.curve, ec.SECP256R1)) or (
        isinstance(key, rsa.RSAPublicKey) and 2048 <= key.key_size <= 4096
    )
    if not good:
        raise NotAllowed("bad_key", 400)
    return raw


def approved(device: Device, signature: str, text: bytes) -> bool:
    if device.approval_key is None or not signature:
        return False
    key = load_der_public_key(bytes(device.approval_key))
    try:
        raw = unb64(signature)
        if isinstance(key, ec.EllipticCurvePublicKey):
            key.verify(raw, text, ec.ECDSA(hashes.SHA256()))
        elif isinstance(key, rsa.RSAPublicKey):
            key.verify(raw, text, padding.PKCS1v15(), hashes.SHA256())
        else:
            return False
    except (InvalidSignature, NotAllowed, ValueError):
        return False
    return True


# Sign-in


@dataclass(frozen=True)
class DeviceCaller:
    owner: Owner
    device: Device


def is_known_return(client: AppClient, url: str) -> bool:
    if url in client.redirect_urls:
        return not client.loopback
    if not client.loopback:
        return False
    parts = urlsplit(url)
    try:
        port = parts.port
    except ValueError:
        return False
    return port is not None and any(
        url == urlsplit(saved)._replace(netloc=f"{urlsplit(saved).hostname}:{port}").geturl()
        for saved in client.redirect_urls
    )


class AppAccess:
    def __init__(self, box: Box, settings: Settings) -> None:
        self._box, self._settings = box, settings
        self.proofs = Proofs(settings)

    def start(self, asked: dict[str, str]) -> str:
        """An app wants to sign in. Everything it says is checked here and fixed for this one sign-in."""
        client = self._settings.app_clients.get(asked.get("client_id", ""))
        if client is None or not self._known_return(client, asked.get("redirect_uri", "")):
            raise NotAllowed("unknown_app", 400)
        good = (
            asked.get("response_type") == "code"
            and asked.get("code_challenge_method") == "S256"
            and CHALLENGE.fullmatch(asked.get("code_challenge", ""))
            and CHALLENGE.fullmatch(asked.get("dpop_jkt", ""))
            and STATE.fullmatch(asked.get("state", ""))
        )
        if not good:
            raise NotAllowed("bad_request", 400)
        if asked.get("approval_key"):
            read_approval_key(asked["approval_key"])
        token = new_token()
        AppRequest.objects.create(
            token_hash=digest(token),
            client=asked["client_id"],
            params={
                "redirect_uri": asked["redirect_uri"],
                "state": asked["state"],
                "challenge": asked["code_challenge"],
                "thumbprint": asked["dpop_jkt"],
                "approval_key": asked.get("approval_key", ""),
                "device_name": one_line(asked.get("device_name", ""), 60) or client.name,
            },
            expires_at=timezone.now() + timedelta(minutes=self._settings.login_request_minutes),
        )
        return token

    def _known_return(self, client: AppClient, url: str) -> bool:
        own = self._settings
        debug = {"android": own.android_debug_return, "ios": own.ios_debug_return}.get(client.platform, False)
        name = own.ios_bundle if client.platform == "ios" else own.android_package
        return is_known_return(client, url) or (debug and url == f"{name}:/back")

    def waiting(self, token: str) -> dict[str, Any] | None:
        row = AppRequest.objects.filter(token_hash=digest(token), expires_at__gt=timezone.now()).first()
        if row is None:
            return None
        client = self._settings.app_clients[row.client]
        return {
            "app": client.name,
            "platform": client.platform,
            "device_name": row.params["device_name"],
            "can_approve": bool(row.params["approval_key"]),
        }

    def prove(self, token: str, user: User) -> str | None:
        """Password and code were just typed for this sign-in. The proof is good for this sign-in only."""
        proof = new_token()
        rows = AppRequest.objects.filter(token_hash=digest(token), expires_at__gt=timezone.now(), user=None)
        return proof if rows.update(user=user, proof_hash=digest(proof)) else None

    def decide(self, token: str, proof: str, *, allow: bool) -> str | None:
        """Use the sign-in once. Returns the address that takes the owner back into the app."""
        with transaction.atomic():
            row = (
                AppRequest.objects.select_for_update()
                .filter(token_hash=digest(token), proof_hash=digest(proof), expires_at__gt=timezone.now())
                .first()
            )
            if row is None or row.user_id is None:
                return None
            params, user = row.params, User.objects.get(pk=row.user_id)
            row.delete()
            with business(user.tenant_id):
                if RemovalRequest.objects.filter(cancelled_at=None).exists():
                    allow = False
                if not allow:
                    record(user.tenant_id, "owner", "Refused a sign-in by an app", "refused")
                    return back(params, error="access_denied")
                device = Device.objects.create(
                    tenant_id=user.tenant_id,
                    user=user,
                    client=row.client,
                    name=params["device_name"],
                    platform=self._settings.app_clients[row.client].platform,
                    key_thumbprint=params["thumbprint"],
                    approval_key=read_approval_key(params["approval_key"]) if params["approval_key"] else None,
                )
                code = new_token()
                AppCode.objects.create(
                    token_hash=digest(code),
                    device=device,
                    challenge=params["challenge"],
                    redirect_url=params["redirect_uri"],
                    expires_at=timezone.now() + timedelta(seconds=self._settings.authorization_code_seconds),
                )
                record(user.tenant_id, "owner", "Allowed a device", "done", {"device": str(device.pk)})
        return back(params, code=code)

    # Tokens

    def _give(self, device: Device, kind: AppToken.Kind, life: timedelta) -> str:
        token = new_token()
        AppToken.objects.create(
            token_hash=digest(token), device=device, kind=kind, expires_at=timezone.now() + life
        )
        return token

    def _answer(self, device: Device, refresh: str) -> dict[str, Any]:
        life = timedelta(minutes=self._settings.app_token_minutes)
        return {
            "access_token": self._give(device, AppToken.Kind.ACCESS, life),
            "refresh_token": refresh,
            "token_type": SCHEME,
            "expires_in": int(life.total_seconds()),
            "device_id": str(device.pk),
        }

    @transaction.atomic
    def swap_code(
        self, client: str, code: str, verifier: str, redirect: str, print_: str
    ) -> dict[str, Any] | None:
        row = AppCode.objects.select_for_update(of=("self",)).select_related("device")
        found = row.filter(token_hash=digest(code)).first()
        if found is None:
            return None
        device = found.device
        if found.used_at is not None:
            self.end(device)  # a code used twice may be stolen
            return None
        challenge = b64(hashlib.sha256(verifier.encode()).digest())
        good = (
            found.expires_at > timezone.now()
            and device.removed_at is None
            and device.client == client
            and found.redirect_url == redirect
            and VERIFIER.fullmatch(verifier) is not None
            and hmac.compare_digest(found.challenge, challenge)
            and hmac.compare_digest(device.key_thumbprint, print_)
        )
        found.used_at = timezone.now()
        found.save(update_fields=["used_at"])
        if not good:
            self.end(device)
            return None
        days = timedelta(days=self._settings.app_refresh_days)
        return self._answer(device, self._give(device, AppToken.Kind.REFRESH, days))

    @transaction.atomic
    def renew(self, client: str, refresh: str, print_: str) -> dict[str, Any] | None:
        """The renewal token stays the same, because it works only with the device's key. So a lost answer costs
        nothing: the app asks again."""
        rows = AppToken.objects.select_related("device").filter(
            token_hash=digest(refresh), kind=AppToken.Kind.REFRESH, expires_at__gt=timezone.now()
        )
        row = rows.filter(device__removed_at=None, device__client=client).first()
        if row is None or not hmac.compare_digest(row.device.key_thumbprint, print_):
            return None
        rows.update(expires_at=timezone.now() + timedelta(days=self._settings.app_refresh_days))
        return self._answer(row.device, refresh)

    def caller(self, token: str, print_: str) -> DeviceCaller:
        now = timezone.now()
        row = (
            AppToken.objects.select_related("device__user__tenant")
            .filter(token_hash=digest(token), kind=AppToken.Kind.ACCESS, expires_at__gt=now)
            .first()
        )
        if row is None or row.device.removed_at is not None:
            raise NotAllowed("sign_in_again")
        device = row.device
        if not hmac.compare_digest(device.key_thumbprint, print_):
            raise NotAllowed("bad_proof")
        if device.last_used is None or device.last_used < now - timedelta(minutes=1):
            Device.objects.filter(pk=device.pk).update(last_used=now)
        return DeviceCaller(owner_of(device.user), device)

    # The owner's view

    @staticmethod
    def end(device: Device) -> None:
        AppToken.objects.filter(device=device).delete()
        AppCode.objects.filter(device=device, used_at=None).delete()
        Device.objects.filter(pk=device.pk, removed_at=None).update(removed_at=timezone.now())

    def devices(self, owner: Owner) -> list[Device]:
        rows = Device.objects.filter(tenant_id=owner.tenant_id, user_id=owner.user_id, removed_at=None)
        return list(rows.order_by("-created_at"))

    def remove(self, owner: Owner, device_id: UUID) -> bool:
        """End a device at once, and every web session of this owner: a lost phone may hold one."""
        with business(owner.tenant_id):
            device = Device.objects.filter(pk=device_id, tenant_id=owner.tenant_id, removed_at=None).first()
            if device is None:
                return False
            self.end(device)
            User.objects.filter(pk=owner.user_id).update(session_epoch=F("session_epoch") + 1)
            record(owner.tenant_id, "owner", "Removed a device", "done", {"device": str(device_id)})
        return True

    def tidy(self) -> None:
        now = timezone.now()
        AppRequest.objects.filter(expires_at__lt=now).delete()
        AppToken.objects.filter(expires_at__lt=now).delete()
        AppCode.objects.filter(expires_at__lt=now - timedelta(days=1)).delete()

    # A lost phone

    @transaction.atomic
    def new_recovery_codes(self, owner: Owner) -> list[str]:
        """Shown once. Making new ones ends the old ones."""
        codes = ["-".join(secrets.token_hex(2) for _ in range(5)) for _ in range(self._settings.recovery_codes)]
        RecoveryCode.objects.filter(user_id=owner.user_id).delete()
        RecoveryCode.objects.bulk_create(
            [RecoveryCode(user_id=owner.user_id, code_hash=digest(f"{owner.user_id}:{code}")) for code in codes]
        )
        with business(owner.tenant_id):
            record(owner.tenant_id, "owner", "Made new recovery codes", "done")
        return codes

    def use_recovery_code(self, user: User, code: str) -> bool:
        text = "-".join(re.findall(r"[0-9a-f]{4}", code.lower()))
        rows = RecoveryCode.objects.filter(user=user, code_hash=digest(f"{user.pk}:{text}"), used_at=None)
        good = rows.update(used_at=timezone.now()) == 1
        with business(user.tenant_id):
            words = "Used a recovery code" if good else "Tried a recovery code"
            record(user.tenant_id, "system", words, "done" if good else "refused")
        return good

    def set_second_contact(self, owner: Owner, contact: str) -> None:
        sealed = self._box.seal({"contact": contact}, f"contact:{owner.user_id}")
        with business(owner.tenant_id):
            SecondContact.objects.update_or_create(
                user_id=owner.user_id, defaults={"sealed": sealed, "set_at": timezone.now()}
            )
            record(owner.tenant_id, "owner", "Set the second contact", "done")

    def second_contact(self, user_id: UUID) -> tuple[str, Any] | None:
        row = SecondContact.objects.filter(user_id=user_id).first()
        return (self._box.open(bytes(row.sealed), f"contact:{user_id}")["contact"], row.set_at) if row else None

    def recovery_state(self, owner: Owner) -> dict[str, Any]:
        return {
            "codes_left": RecoveryCode.objects.filter(user_id=owner.user_id, used_at=None).count(),
            "has_contact": SecondContact.objects.filter(user_id=owner.user_id).exists(),
        }

    def end_everything(self, user: User) -> None:
        with business(user.tenant_id):
            end_all_access(user.pk)
            record(user.tenant_id, "system", "Ended all access after a lost device", "done")


def back(params: dict[str, Any], **answer: str) -> str:
    link = "&" if urlsplit(params["redirect_uri"]).query else "?"
    return str(params["redirect_uri"]) + link + urlencode({**answer, "state": params["state"]})
