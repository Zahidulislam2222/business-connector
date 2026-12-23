"""A phone or PC of our own: signs in like the real apps, signs every request, and approves with its second key."""

from __future__ import annotations

import base64
import functools
import hashlib
import json
import re
import secrets
import struct
import time
from html import unescape
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit
from uuid import uuid4

import httpx
import jsonschema
import pyotp
from checks import check
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

ORIGIN = "http://localhost:8400"
BACK = {"android": "https://connect.mehzsolution.com/app/back", "windows": "http://127.0.0.1:53111/back"}


def b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode().rstrip("=")


def pack(value: Any) -> str:
    return b64(json.dumps(value).encode())


class App:
    """One installed app of one owner."""

    def __init__(self, shop: Any, client: str = "android", *, approves: bool = True) -> None:
        self.shop, self.client, self.version = shop, client, f"{client}/1"
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=shop.app), base_url=ORIGIN)
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.approval_key: Any = None
        if approves:
            is_phone = client == "android"
            self.approval_key = (
                ec.generate_private_key(ec.SECP256R1()) if is_phone else rsa.generate_private_key(65537, 2048)
            )
        self.access = self.refresh = self.device_id = ""
        self.clock = 0.0

    # Signing

    def jwk(self) -> dict[str, str]:
        numbers = self.key.public_key().public_numbers()
        x, y = (b64(value.to_bytes(32)) for value in (numbers.x, numbers.y))
        return {"kty": "EC", "crv": "P-256", "x": x, "y": y}

    def thumbprint(self) -> str:
        text = json.dumps(self.jwk(), separators=(",", ":"), sort_keys=True)
        return b64(hashlib.sha256(text.encode()).digest())

    def proof(self, method: str, path: str, token: str | None = None, **change: Any) -> str:
        head = {"typ": "dpop+jwt", "alg": "ES256", "jwk": self.jwk()} | change.pop("head", {})
        body = {
            "jti": secrets.token_urlsafe(16),
            "htm": method,
            "htu": ORIGIN + path,
            "iat": int(time.time() + self.clock),
        }
        if token is not None:
            body["ath"] = b64(hashlib.sha256(token.encode()).digest())
        text = f"{pack(head)}.{pack(body | change)}"
        r, s = decode_dss_signature(self.key.sign(text.encode(), ec.ECDSA(hashes.SHA256())))
        return f"{text}.{b64(r.to_bytes(32) + s.to_bytes(32))}"

    def approval(self, command: str, target: str, fingerprint: str, key: str | None = None) -> dict[str, str]:
        key = key or str(uuid4())
        text = "\n".join(["business-connector approval v1", command, target, fingerprint, key]).encode()
        if isinstance(self.approval_key, rsa.RSAPrivateKey):
            signature = self.approval_key.sign(text, padding.PKCS1v15(), hashes.SHA256())
        elif self.approval_key is not None:
            signature = self.approval_key.sign(text, ec.ECDSA(hashes.SHA256()))
        else:
            signature = b""
        return {"fingerprint": fingerprint, "key": key, "signature": b64(signature)}

    # Sign-in

    def question(self, **change: str) -> dict[str, str]:
        self.verifier = secrets.token_urlsafe(48)
        self.state = secrets.token_urlsafe(16)
        asked = {
            "client_id": self.client,
            "response_type": "code",
            "redirect_uri": BACK[self.client],
            "code_challenge": b64(hashlib.sha256(self.verifier.encode()).digest()),
            "code_challenge_method": "S256",
            "state": self.state,
            "dpop_jkt": self.thumbprint(),
            "device_name": f"{self.shop.name}'s {self.client}",
        }
        if self.approval_key is not None:
            public = self.approval_key.public_key()
            asked["approval_key"] = b64(public.public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo))
        return asked | change

    async def start(self, **change: str) -> httpx.Response:
        """The app opens the browser. The browser here is one without any web sign-in."""
        self.browser = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.shop.app), base_url=ORIGIN, headers={"Origin": ORIGIN}
        )
        sent = await self.browser.get("/app/authorize?" + urlencode(self.question(**change)))
        return await self.browser.get(sent.headers["location"]) if sent.status_code == 302 else sent

    async def post(self, page: httpx.Response, path: str, **fields: str) -> httpx.Response:
        hidden = dict(re.findall(r'type="hidden" name="(\w+)" value="([^"]*)"', page.text))
        return await self.browser.post(path, data=hidden | fields)

    async def type_password(self, page: httpx.Response, **change: str) -> httpx.Response:
        from conftest import PASSWORD

        await self.shop.forget_code()
        typed = {"email": self.shop.email, "password": PASSWORD, "code": pyotp.TOTP(self.shop.secret).now()}
        return await self.post(page, "/app/signin", **(typed | change))

    async def get_code(self, choice: str = "allow") -> str:
        allow = await self.type_password(await self.start())
        check(allow.status_code == 200 and "Allow this device" in allow.text, allow.text)
        done = await self.post(allow, "/app/allow", choice=choice)
        link = unescape(re.search(r'class="button" href="([^"]+)"', done.text)[1])  # type: ignore[index]
        check(link.startswith(BACK[self.client]), link)
        answer = {k: v[0] for k, v in parse_qs(urlsplit(link).query).items()}
        check(answer["state"] == self.state, answer)
        return answer.get("code", answer.get("error", ""))

    async def token(self, **form: str) -> httpx.Response:
        headers = {"DPoP": self.proof("POST", "/app/token"), "X-App-Version": self.version}
        return await self.http.post("/app/token", data={"client_id": self.client, **form}, headers=headers)

    async def swap(self, code: str, **change: str) -> httpx.Response:
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "code_verifier": self.verifier,
            "redirect_uri": BACK[self.client],
        }
        return await self.token(**(form | change))

    async def sign_in(self) -> App:
        answer = await self.swap(await self.get_code())
        check(answer.status_code == 200, answer.text)
        self.take(answer.json())
        return self

    def take(self, tokens: dict[str, Any]) -> None:
        self.access, self.refresh, self.device_id = (
            tokens[name] for name in ("access_token", "refresh_token", "device_id")
        )

    async def renew(self) -> httpx.Response:
        return await self.token(grant_type="refresh_token", refresh_token=self.refresh)

    # The API

    async def send(self, method: str, path: str, body: Any = None, **more: Any) -> httpx.Response:
        """`path` is without /api/v1. `headers` in `more` win over the usual ones."""
        whole = "/api/v1" + path
        headers = {
            "Authorization": "DPoP " + self.access,
            "DPoP": self.proof(method, whole.split("?")[0], self.access),
            "X-App-Version": self.version,
        } | more.pop("headers", {})
        if body is not None:
            more["json"] = body
        answer = await self.http.request(method, whole, headers=headers, **more)
        fits_the_contract(method, path.split("?")[0], answer)
        return answer

    async def do(self, method: str, path: str, body: Any = None, status: int = 200) -> Any:
        answer = await self.send(method, path, body)
        check(answer.status_code == status, method, path, answer.status_code, answer.text)
        return answer.json()

    async def changes(self, after: int = 0) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        while True:
            page = await self.do("GET", f"/changes?after={after}")
            found, after = found + page["changes"], page["cursor"]
            if not page["more"]:
                return found

    async def upload(
        self, content: bytes, media: str, file_id: str | None = None, **headers: str
    ) -> httpx.Response:
        file_id = file_id or str(uuid4())
        usual = {"Content-Type": media, "X-Content-SHA256": hashlib.sha256(content).hexdigest()}
        return await self.send("PUT", f"/files/{file_id}", content=content, headers=usual | headers)

    # Usual things

    async def profile(self, **values: Any) -> dict[str, Any]:
        """Change the details; approve when the server asks for it."""
        now = await self.do("GET", "/profile")
        body = {
            k: v for k, v in now.items() if k not in ("id", "version", "ai_on", "ai_agreed", "details_changed")
        }
        save = {"version": now["version"], "profile": body | values}
        answer = await self.send("PUT", "/profile", save)
        if answer.status_code == 428:
            save["approval"] = self.approval("details", "profile", answer.json()["fingerprint"])
            answer = await self.send("PUT", "/profile", save)
        check(answer.status_code == 200, answer.text)
        return dict(answer.json())

    async def ready(self) -> App:
        """A business that can issue: its details, one tax rate, two prices, one customer."""
        await self.profile(
            legal_name="Hill Plumbing Ltd",
            address="2 Mill Lane\nLeeds LS1 4AB",
            tax_number="GB123456789",
            payment_words="Bank transfer to 00-00-00 00000000",
            customer_source="own",
        )
        self.rate, self.tap, self.hour, self.anna = (str(uuid4()) for _ in range(4))
        await self.do("PUT", f"/tax-rates/{self.rate}", {"version": 0, "name": "VAT", "percent": "20"})
        tap = {"version": 0, "name": "Kitchen tap", "unit": "each", "price": 8950, "tax_rate_id": self.rate}
        await self.do("PUT", f"/prices/{self.tap}", tap)
        hour = {"version": 0, "name": "Labour", "unit": "hour", "price": 4500, "tax_rate_id": self.rate}
        await self.do("PUT", f"/prices/{self.hour}", hour)
        anna = {"version": 0, "name": "Anna Cole", "address": "9 High Street\nLeeds LS2 7AA"}
        await self.do("PUT", f"/customers/{self.anna}", anna)
        return self

    def line(self, item: str | None = None, quantity: str = "1", **values: Any) -> dict[str, Any]:
        usual: dict[str, Any] = {"id": str(uuid4()), "name": "Kitchen tap", "unit": "each", "quantity": quantity}
        if item:
            usual |= {"price_from": "list", "item_id": item, "tax_rate_id": self.rate}
        return usual | values

    async def draft(self, document_id: str | None = None, version: int = 0, **values: Any) -> dict[str, Any]:
        body = {"version": version, "kind": "quote", "customer_id": self.anna, "about": "New tap", "days": 30}
        body |= {"lines": [self.line(self.tap)]} | values
        return dict(await self.do("PUT", f"/documents/{document_id or uuid4()}", body))

    async def issue(self, document: dict[str, Any], status: int = 200, **more: Any) -> dict[str, Any]:
        approval = self.approval("issue", document["id"], document["fingerprint"])
        body = {"approval": approval} | more
        return dict(await self.do("POST", f"/documents/{document['id']}/issue", body, status))

    async def mark(self, document: dict[str, Any], word: str, status: int = 200) -> dict[str, Any]:
        body = {"key": str(uuid4()), "mark": word}
        return dict(await self.do("POST", f"/documents/{document['id']}/mark", body, status))


@functools.cache
def contract() -> dict[str, Any]:
    from api.contract import openapi

    return openapi()


def fits_the_contract(method: str, path: str, answer: httpx.Response) -> None:
    """Every answer that any test gets is compared with the contract file's own classes."""
    if not answer.headers.get("content-type", "").startswith("application/json"):
        return
    shape = re.sub(r"[0-9a-f]{8}-[0-9a-f-]{27}", "{}", path)
    for known, entry in contract()["paths"].items():
        if re.sub(r"\{\w+\}", "{}", known) == shape and method.lower() in entry:
            responses = entry[method.lower()]["responses"]
            found = responses["200" if answer.status_code == 200 else "default"]
            schema = found["content"]["application/json"]["schema"]
            jsonschema.validate(answer.json(), schema | {"components": contract()["components"]})
            return
    check(answer.status_code in (401, 404, 405, 426), "not in the contract", method, path, answer.status_code)


def voice(seconds: int = 4, size: int = 2_000) -> bytes:
    """The smallest file that states its length the way an M4A recording does."""

    def box(name: bytes, content: bytes) -> bytes:
        return struct.pack(">I4s", len(content) + 8, name) + content

    header = struct.pack(">IIIII", 0, 0, 0, 1000, seconds * 1000) + bytes(80)
    return box(b"ftyp", b"M4A \0\0\0\0") + box(b"moov", box(b"mvhd", header)) + box(b"mdat", bytes(size))


def photo(*, located: bool = False, size: tuple[int, int] = (64, 48)) -> bytes:
    import io

    from PIL import Image

    out, picture = io.BytesIO(), Image.new("RGB", size, "green")
    marks = Image.Exif()
    if located:
        marks.get_ifd(0x8825)[1] = "N"
    picture.save(out, "JPEG", exif=marks)
    return out.getvalue()
