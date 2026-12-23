"""A real Postgres, the real app, and stand-ins for the three providers.

BC_TEST_ADMIN_URL must point at a throwaway Postgres 18 server (see README, "Tests").
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import re
import secrets
import shutil
import tempfile
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import parse_qs, urlsplit

import django
import httpx
import psycopg
import pyotp
import pytest
from checks import check
from django.core.management import call_command
from fakes import World
from psycopg import sql

from connector.settings import Settings

ORIGIN = "http://localhost:8400"
CLIENT = json.loads('{"client_name": "Claude", "token_endpoint_auth_method": "none"}')
CALLBACK = "https://claude.ai/api/mcp/auth_callback"
PASSWORD = secrets.token_urlsafe(16)


def prepare_database() -> dict[str, str]:
    """A new database with the same two accounts as on the server."""
    admin = os.environ["BC_TEST_ADMIN_URL"]
    place = urlsplit(admin)
    name, word = "bc_test_" + secrets.token_hex(4), place.password or ""
    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute("SELECT pg_advisory_lock(1)")  # several test runs may start together
        for role in ("connector_owner", "connector_app"):
            exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone()
            verb = sql.SQL("ALTER" if exists else "CREATE")
            conn.execute(
                sql.SQL("{} ROLE {} LOGIN PASSWORD {}").format(verb, sql.Identifier(role), sql.Literal(word))
            )
        conn.execute(sql.SQL("CREATE DATABASE {} OWNER connector_owner").format(sql.Identifier(name)))
    base = f"{place.hostname}:{place.port}/{name}"
    urls = {role: f"postgresql://connector_{role}:{word}@{base}" for role in ("owner", "app")}
    return {**urls, "name": name, "admin": admin}


URLS: dict[str, str] = {}


def pytest_configure() -> None:
    URLS.update(prepare_database())
    os.environ |= {
        "DJANGO_SETTINGS_MODULE": "server.settings",
        "BC_DATABASE_URL": URLS["app"],
        "BC_SECRET_KEY": secrets.token_hex(32),
        "BC_ENCRYPTION_KEYS": "k1:" + base64.b64encode(secrets.token_bytes(32)).decode(),
        "BC_PUBLIC_URL": ORIGIN,
        "BC_GOOGLE_CLIENT_ID": "google-client",
        "BC_GOOGLE_CLIENT_SECRET": secrets.token_hex(8),
        "BC_HUBSPOT_CLIENT_ID": "hubspot-client",
        "BC_HUBSPOT_CLIENT_SECRET": secrets.token_hex(8),
        "BC_PROVIDER_RETRY_WAIT": "0.01",
        "BC_PROVIDER_RETRY_WAIT_MAX": "0.02",
        "BC_LOGIN_RATE": "10000",
        "BC_REGISTER_RATE": "10000",
        "BC_PAGE_RATE": "100000",
        "BC_TOOL_RATE": "10000",
        "BC_RECHECK_EVERY": "3600",
        "BC_FILES_DIR": tempfile.mkdtemp(prefix="bc-test-files-"),
        "BC_ANTHROPIC_KEY": "not-a-real-key",
        "BC_OPENROUTER_KEY": "not-a-real-key",
        "BC_JOB_RETRY_SECONDS": "0",
        "BC_FILES_FREE_BYTES_MIN": "1000",
    }
    django.setup()
    from django.db import connections

    # The same split as on the server: the table owner prepares, the weaker account runs the app.
    connections.settings["owner"] = connections.settings["default"] | {"USER": "connector_owner"}
    call_command("migrate", database="owner", verbosity=0)
    connections["owner"].close()


def pytest_unconfigure() -> None:
    if URLS:
        shutil.rmtree(os.environ["BC_FILES_DIR"], ignore_errors=True)
        with psycopg.connect(URLS["admin"], autocommit=True) as conn:
            conn.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(URLS["name"])))


@pytest.fixture(scope="session")
def database() -> dict[str, str]:
    return URLS


@pytest.fixture(scope="session")
def settings() -> Settings:
    from server.settings import VALUES

    return VALUES


@asynccontextmanager
async def running(built: Any) -> AsyncIterator[None]:
    """Start and stop the app inside one task, as a real server does."""
    started, stop = asyncio.Event(), asyncio.Event()

    async def serve() -> None:
        async with built.router.lifespan_context(built):
            started.set()
            await stop.wait()

    task, ready = asyncio.create_task(serve()), asyncio.create_task(started.wait())
    await asyncio.wait({task, ready}, return_when=asyncio.FIRST_COMPLETED)
    try:
        if task.done():
            await task
        yield
    finally:
        ready.cancel()
        stop.set()
        await task


@pytest.fixture(scope="session")
def world() -> World:
    return World()


@pytest.fixture(scope="session")
async def app(settings: Settings, world: World) -> AsyncIterator[Any]:
    from connector.parts import make
    from server.asgi import build

    built = build(make(settings, world, world.speech, world.writer))
    async with running(built):
        yield built


@pytest.fixture(autouse=True)
def no_leftover_faults(world: World) -> Iterator[None]:
    world.reset()
    yield
    world.reset()


async def in_thread(work: Any, *values: Any, **more: Any) -> Any:
    from connector.data import in_db

    return await in_db(work, *values, **more)


class Business:
    """One owner with a browser and a connected Claude."""

    def __init__(self, app: Any, world: World, settings: Settings, name: str) -> None:
        self.app, self.world, self.settings, self.name = app, world, settings, name
        self.email = f"{name}@example.test"
        self.data = world.account(name)
        self.web = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=ORIGIN, headers={"Origin": ORIGIN}
        )
        self.secret: str
        self.token: str
        self.refresh: str
        self.client_id: str

    @property
    def parts(self) -> Any:
        from connector.parts import parts

        return parts()

    async def set_up(self, timezone: str = "Asia/Dhaka") -> None:
        invite = await in_thread(self.parts.accounts.invite, self.name.title(), self.email, timezone)
        page = await self.web.get("/welcome/" + invite)
        self.secret = re.search(r"<code>([A-Z2-7]{32})</code>", page.text)[1]  # type: ignore[index]
        form = {"password": PASSWORD, "again": PASSWORD, "code": pyotp.TOTP(self.secret).now()}
        done = await self.form("/welcome/" + invite, page="/welcome/" + invite, **form)
        check(done.status_code == 200, done.text)
        await self.sign_in()

    async def forget_code(self) -> None:
        """Codes work once. Tests cannot wait 30 seconds each time, so this clears the memory of the last one."""
        from connector.models import User

        await in_thread(User.objects.filter(email=self.email).update, totp_last_step=0)

    async def sign_in(self, page: str = "/signin", **change: str) -> httpx.Response:
        await self.forget_code()
        return await self.try_sign_in(page, **change)

    async def try_sign_in(self, page: str = "/signin", **change: str) -> httpx.Response:
        form = {"email": self.email, "password": PASSWORD, "code": pyotp.TOTP(self.secret).now(), **change}
        return await self.form(page, page=page, **form)

    async def form(self, path: str, page: str = "/connections", **fields: str) -> httpx.Response:
        shown = await self.web.get(page)
        key = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', shown.text)[1]  # type: ignore[index]
        return await self.web.post(path, data={"csrfmiddlewaretoken": key, **fields})

    async def connect(self, provider: str) -> httpx.Response:
        if provider == "stripe":
            key = "rk_test_" + self.name.ljust(20, "0")
            self.world.accounts[key] = self.data
            return await self.form("/connections/stripe/key", key=key)
        page = await self.form(f"/connections/{provider}/connect")
        link = re.search(r'url=([^"]+)"', page.text)[1].replace("&amp;", "&")  # type: ignore[index]
        query = {k: v[0] for k, v in parse_qs(urlsplit(link).query).items()}
        code = f"code-{self.name}-{provider}-{secrets.token_hex(4)}"
        self.world.codes[code] = self.name
        if "code_challenge" in query:
            self.world.challenges[code] = query["code_challenge"]
        return await self.web.get(
            f"/connections/{provider}/callback", params={"code": code, "state": query["state"]}
        )

    async def register(self, redirect: str = CALLBACK) -> httpx.Response:
        return await self.web.post("/register", json={**CLIENT, "redirect_uris": [redirect]})

    async def connect_claude(self, *, may_request: bool = True, redirect: str = CALLBACK) -> None:
        self.client_id = (await self.register(redirect)).json()["client_id"]
        code, verifier = await self.ask_code(may_request=may_request, redirect=redirect)
        tokens = (await self.swap_code(code, verifier, redirect)).json()
        self.token, self.refresh = tokens["access_token"], tokens["refresh_token"]

    async def ask_code(self, *, may_request: bool = True, redirect: str = CALLBACK) -> tuple[str, str]:
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        params = {
            "client_id": self.client_id,
            "redirect_uri": redirect,
            "response_type": "code",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": "st&<1>",
            "scope": "business.read business.request",
            "resource": ORIGIN + "/mcp",
        }
        sent = await self.web.get("/authorize", params=params)
        page = sent.headers["location"].removeprefix(ORIGIN)
        fields = {"request": page.split("request=")[1], "choice": "allow"}
        if may_request:
            fields["may_request"] = "yes"
        done = await self.form("/allow", page=page, **fields)
        link = re.search(r'url=([^"]+)"', done.text)[1].replace("&amp;", "&")  # type: ignore[index]
        query = parse_qs(urlsplit(link).query)
        check(link.startswith(redirect) and query["state"] == ["st&<1>"], link)
        return query["code"][0], verifier

    async def swap_code(self, code: str, verifier: str, redirect: str = CALLBACK) -> httpx.Response:
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "code_verifier": verifier,
            "redirect_uri": redirect,
            "client_id": self.client_id,
        }
        return await self.web.post("/token", data=form)

    async def swap_refresh(self, token: str) -> httpx.Response:
        form = {"grant_type": "refresh_token", "refresh_token": token, "client_id": self.client_id}
        return await self.web.post("/token", data=form)

    async def rpc(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        token: str | None = None,
        *,
        signed_in: bool = True,
    ) -> httpx.Response:
        body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
        headers = {
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": "2025-11-25",
        }
        if signed_in:
            headers["Authorization"] = "Bearer " + (token or self.token)
        return await self.web.post("/mcp", json=body, headers=headers)

    async def ask(self, tool: str, **arguments: Any) -> tuple[bool, Any]:
        """(worked, answer) for one tool call, the way Claude sees it."""
        answer = (await self.rpc("tools/call", {"name": tool, "arguments": arguments})).json()["result"]
        if answer.get("isError"):
            return False, answer["content"][0]["text"]
        return True, answer["structuredContent"]

    async def decide(
        self, action: dict[str, Any], choice: str = "approve", exact: str | None = None
    ) -> httpx.Response:
        page = f"/actions/{action['action_id']}"
        shown = (await self.web.get(page)).text
        found = re.search(r'name="exact" value="([0-9a-f]{64})"', shown)
        return await self.form(f"{page}/{choice}", exact=exact or (found[1] if found else "0" * 64))

    async def result(self, action: dict[str, Any]) -> str:
        worked, answer = await self.ask("list_requests", action_id=action["action_id"])
        check(worked, answer)
        return str(answer["requests"][0]["state"])

    def add_contact(self, first: str, last: str = "", email: str = "") -> str:
        new_id = str(100 + len(self.data["contacts"]))
        self.data["contacts"][new_id] = {
            "firstname": first,
            "lastname": last,
            "email": email or f"{first}{new_id}@example.test".lower(),
        }
        return new_id

    def bookings(self) -> list[dict[str, Any]]:
        return [
            event
            for calendar in self.data["calendars"].values()
            for event in calendar.values()
            if event["status"] != "cancelled"
        ]


@pytest.fixture
async def make_business(app: Any, world: World, settings: Settings) -> AsyncIterator[Any]:
    made: list[Business] = []

    async def make(*, connected: bool = True, may_request: bool = True, timezone: str = "Asia/Dhaka") -> Business:
        business = Business(app, world, settings, "biz" + secrets.token_hex(4))
        made.append(business)
        await business.set_up(timezone)
        if connected:
            for provider in ("hubspot", "google", "stripe"):
                done = await business.connect(provider)
                check(done.status_code == 302, provider, done.text)
        await business.connect_claude(may_request=may_request)
        return business

    yield make
    for business in made:
        await business.web.aclose()


@pytest.fixture
async def shop(make_business: Any) -> Business:
    business: Business = await make_business()
    return business


def soon(days: int = 3, hour: int = 15) -> str:
    """A start time in the coming days, without a zone, as Claude would send it."""
    return time.strftime(f"%Y-%m-%dT{hour:02d}:00", time.gmtime(time.time() + days * 86400))
