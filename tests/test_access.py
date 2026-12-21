"""Who gets in: owner sign-in, Claude's access, separation between businesses, and connections."""

from __future__ import annotations

import asyncio
import base64
import re
import secrets
import time
from dataclasses import replace
from typing import Any

import httpx
import psycopg
import pyotp
import pytest
from checks import check
from conftest import CALLBACK, ORIGIN, PASSWORD, Business, in_thread, running, soon
from django.db import OperationalError

from connector.crypto import Box
from connector.limits import Limits
from connector.providers.http import ProviderHttp
from connector.settings import Settings
from server.asgi import build

# Owner sign-in


async def test_wrong_details_and_used_codes_are_refused(shop: Business) -> None:
    code = pyotp.TOTP(shop.secret).now()
    shop.web.cookies.clear()
    answers = []
    for change in ({"password": secrets.token_hex(8)}, {"code": "000000"}, {"email": "nobody@example.test"}):
        answers.append(await shop.sign_in(**change))
    texts = {re.sub(r'value="[^"]+"', "", a.text) for a in answers}
    check({a.status_code for a in answers} == {401} and len(texts) == 1, "same answer for all")
    check((await shop.try_sign_in(code=code)).status_code == 302)
    shop.web.cookies.clear()
    check((await shop.try_sign_in(code=code)).status_code == 401, "a code works once")


async def test_the_same_code_twice_at_once_signs_in_once(shop: Business) -> None:
    await shop.forget_code()
    accounts, code = shop.parts.accounts, pyotp.TOTP(shop.secret).now()
    both = await asyncio.gather(*(in_thread(accounts.sign_in, shop.email, PASSWORD, code) for _ in range(4)))
    check(sum(user is not None for user in both) == 1, both)


async def test_sign_in_pauses_after_many_wrong_tries(shop: Business) -> None:
    shop.web.cookies.clear()
    for _ in range(5):
        await shop.sign_in(password=secrets.token_hex(8))
    check((await shop.sign_in()).status_code == 401)


async def test_sessions_end(shop: Business, database: dict[str, str], monkeypatch: pytest.MonkeyPatch) -> None:
    cookie = shop.web.cookies["session"]
    check((await shop.web.get("/home")).status_code == 200)
    with psycopg.connect(database["owner"]) as conn:
        keys = {row[0] for row in conn.execute("SELECT session_key FROM django_session").fetchall()}
    check(keys and cookie not in keys, "the table must not hold usable session keys")
    check((await shop.form("/signout")).status_code == 302)
    old = await shop.web.get("/home", headers={"Cookie": "session=" + cookie})
    check(old.headers["location"].startswith("/signin"))
    await shop.sign_in()
    check((await shop.web.get("/home")).status_code == 200)
    later = time.time() + 13 * 3600  # used all the time, but older than 12 hours
    monkeypatch.setattr("connector.views.time.time", lambda: later)
    check((await shop.web.get("/home")).status_code == 302)


async def test_invites_work_once(shop: Business) -> None:
    accounts = shop.parts.accounts
    first = await in_thread(accounts.invite, "Again", shop.email, "Asia/Dhaka")
    second = "/welcome/" + await in_thread(accounts.invite, "Again", shop.email, "Asia/Dhaka")
    check((await shop.web.get("/welcome/" + first)).status_code == 404)
    page = (await shop.web.get(second)).text
    code = pyotp.TOTP(page.split("<code>")[1][:32]).now()
    form = {"password": PASSWORD, "again": PASSWORD, "code": code}
    for bad in (dict.fromkeys(("password", "again"), "x" * 11), {"again": PASSWORD + "1"}, {"code": "000000"}):
        check((await shop.form(second, page=second, **(form | bad))).status_code == 400, bad)
    check((await shop.form(second, page=second, **form)).status_code == 200)
    check((await shop.form(second, **form, page="/signin")).status_code == 404)
    check((await shop.web.get("/home")).status_code == 302, "older sessions end when the password changes")


async def test_forms_from_other_places_are_refused(shop: Business) -> None:
    key = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', (await shop.web.get("/home")).text)
    check(key)
    good = {"csrfmiddlewaretoken": key[1]}  # type: ignore[index]
    tries = [
        await shop.web.post("/signout", data={"csrfmiddlewaretoken": "0" * 64}),
        await shop.web.post("/signout", data={}),
        await shop.web.post("/signout", data=good, headers={"Origin": "https://evil.example"}),
        await shop.web.post("/signout", data=good, headers={"Origin": "null"}),
        await shop.web.post("/signin", data={}),
    ]
    check([t.status_code for t in tries] == [403] * 5, [t.status_code for t in tries])
    check((await shop.web.get("/home")).status_code == 200)


async def test_after_sign_in_only_own_pages_open(shop: Business) -> None:
    shop.web.cookies.clear()
    asked = await shop.web.get("/activity")
    check(asked.headers["location"] == "/signin?next=%2Factivity", asked.headers)
    for target, wanted in (
        ("/activity", "/activity"),
        ("//evil.example", "/home"),
        ("https://evil.example", "/home"),
    ):
        shop.web.cookies.clear()
        done = await shop.sign_in(page="/signin?next=" + target)
        check(done.headers["location"] == wanted, target, done.headers["location"])


# Claude's access


async def test_claude_is_told_where_to_sign_in(shop: Business) -> None:
    answer = await shop.rpc("tools/list", signed_in=False)
    link = answer.headers["www-authenticate"].split('resource_metadata="')[1].split('"')[0]
    check(answer.status_code == 401 and link.startswith(ORIGIN), link)
    about = (await shop.web.get(link.removeprefix(ORIGIN))).json()
    check(about["resource"] == ORIGIN + "/mcp", about)
    server = (await shop.web.get("/.well-known/oauth-authorization-server")).json()
    check(server["code_challenge_methods_supported"] == ["S256"] and server["registration_endpoint"], server)
    check((await shop.rpc("tools/list", token=secrets.token_hex(16))).status_code == 401)


async def test_only_claude_can_register(shop: Business) -> None:
    for bad in (
        "https://evil.example/cb",
        "http://claude.ai/api/mcp/auth_callback",
        "http://localhost.evil.example/x",
    ):
        check((await shop.register(bad)).status_code == 400, bad)


async def test_program_on_own_computer_may_use_any_port(shop: Business) -> None:
    await shop.connect_claude(redirect="http://localhost:1111/callback")
    code, verifier = await shop.ask_code(redirect="http://localhost:2222/callback")
    good = await shop.swap_code(code, verifier, "http://localhost:2222/callback")
    check(good.status_code == 200, good.text)
    params = {"client_id": shop.client_id, "redirect_uri": "http://localhost:2222/other", "response_type": "code"}
    check((await shop.web.get("/authorize", params=params)).status_code == 400)


async def test_codes_need_the_right_proof_and_work_once(shop: Business) -> None:
    code, verifier = await shop.ask_code()
    check((await shop.swap_code(code, secrets.token_urlsafe(48))).status_code == 400)
    first = await shop.swap_code(code, verifier)
    check(first.status_code == 200, first.text)
    check((await shop.swap_code(code, verifier)).json()["error"] == "invalid_grant")
    check(
        (await shop.rpc("tools/list", token=first.json()["access_token"])).status_code == 401, "ended after reuse"
    )


async def test_refresh_changes_every_time_and_old_ones_end_access(
    shop: Business, database: dict[str, str]
) -> None:
    old = shop.refresh
    new = (await shop.swap_refresh(old)).json()
    check(
        new["refresh_token"] != old
        and (await shop.rpc("tools/list", token=new["access_token"])).status_code == 200
    )
    check((await shop.swap_refresh(old)).json()["error"] == "invalid_grant")
    check(
        (await shop.rpc("tools/list", token=new["access_token"])).status_code == 200, "a quick repeat is harmless"
    )
    with psycopg.connect(database["owner"]) as conn:
        conn.execute(
            "UPDATE connector_claudetoken SET used_at = used_at - interval '5 minutes' WHERE used_at IS NOT NULL"
        )
    check((await shop.swap_refresh(old)).status_code == 400)
    check((await shop.rpc("tools/list", token=new["access_token"])).status_code == 401)
    check((await shop.swap_refresh(new["refresh_token"])).status_code == 400)


async def test_owner_can_refuse_and_remove_claude(shop: Business) -> None:
    page = (await shop.web.get("/connections")).text
    grant = page.split('action="/claude/')[1][:36]
    check((await shop.form(f"/claude/{grant}/remove")).status_code == 302)
    check((await shop.rpc("tools/list")).status_code == 401)
    params = {
        "client_id": shop.client_id,
        "redirect_uri": CALLBACK,
        "response_type": "code",
        "code_challenge": "x" * 43,
        "code_challenge_method": "S256",
        "state": "s",
    }
    wrong = await shop.web.get("/authorize", params=params | {"resource": "https://evil.example/mcp"})
    check("invalid_target" in wrong.headers["location"], wrong.headers)
    path = (await shop.web.get("/authorize", params=params)).headers["location"].removeprefix(ORIGIN)
    fields = {"request": path.split("request=")[1], "choice": "refuse"}
    check("error=access_denied" in (await shop.form("/allow", page=path, **fields)).text)
    check((await shop.web.get(path)).status_code == 404)


# Separation between businesses


async def test_businesses_never_see_each_other(shop: Business, make_business: Any, settings: Settings) -> None:
    other: Business = await make_business()
    person = shop.add_contact("Secretperson")
    _, asked = await shop.ask("request_booking", customer_id=person, start=soon())

    worked, answer = await other.ask("find_customers", words="Secretp")
    check(worked and answer["customers"] == [], answer)
    worked, text = await other.ask("list_requests", action_id=asked["action_id"])
    check(not worked and "no such request" in text, text)
    check((await other.ask("list_requests"))[1] == {"requests": []})
    check((await other.web.get(f"/actions/{asked['action_id']}")).status_code == 404)
    exact = (await shop.web.get(f"/actions/{asked['action_id']}")).text.split('name="exact" value="')[1][:64]
    check((await other.form(f"/actions/{asked['action_id']}/approve", exact=exact)).status_code == 409)
    grant = (await shop.web.get("/connections")).text.split('action="/claude/')[1][:36]
    await other.form(f"/claude/{grant}/remove")
    check((await shop.rpc("tools/list")).status_code == 200)
    check("Secretperson" not in (await other.web.get("/activity")).text and not shop.bookings())

    with psycopg.connect(settings.database_url.get_secret_value()) as conn:  # the app's own database account
        for table in (
            "connector_action",
            "connector_activity",
            "connector_connection",
            "connector_bookingcalendar",
        ):
            row = conn.execute(psycopg.sql.SQL("SELECT count(*) FROM {}").format(psycopg.sql.Identifier(table)))
            check(row.fetchone() == (0,), table)
        conn.commit()
        for statement in (
            "UPDATE connector_activity SET actor = 'owner'",
            "DELETE FROM connector_activity",
            "DELETE FROM connector_action",
            "UPDATE connector_tenant SET name = 'x'",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(statement)
            conn.rollback()


# Connections


async def test_connecting_belongs_to_the_browser_that_started_it(shop: Business, make_business: Any) -> None:
    other: Business = await make_business(connected=False)
    page = await shop.form("/connections/google/connect")
    state = page.text.split("state=")[1].split("&")[0]
    shop.world.codes["stolen"] = shop.name
    tried = await other.web.get("/connections/google/callback", params={"state": state, "code": "stolen"})
    check(tried.status_code == 400 and "expired" in tried.text, tried.status_code)
    cancelled = await shop.web.get("/connections/google/callback", params={"error": "access_denied"})
    check(cancelled.status_code == 400 and "was not connected" in cancelled.text)


async def test_reconnecting_keeps_the_same_calendar(shop: Business) -> None:
    check((await shop.form("/connections/google/disconnect")).status_code == 302)
    worked, text = await shop.ask("list_bookings", first_day=soon()[:10])
    check(not worked and "not connected" in text, text)
    await shop.connect("google")
    check(len(shop.data["calendars"]) == 1)


async def test_only_stripe_test_keys(shop: Business) -> None:
    for start in ("rk_live_", "sk_live_", "pk_test_", "pat-na1-"):
        tried = await shop.form("/connections/stripe/key", key=start + "a" * 24)
        check(tried.status_code == 400 and "Only a Stripe test key" in tried.text, start)
    for start in ("rk_test_", "sk_test_"):
        tried = await shop.form("/connections/stripe/key", key=start + "b" * 24)
        check(tried.status_code == 400 and "Only a Stripe test key" not in tried.text, "refused by Stripe itself")
    key = "sk_test_" + shop.name.ljust(20, "0")
    shop.world.accounts[key] = shop.data
    check((await shop.form("/connections/stripe/key", key=key)).status_code == 302)
    check(key not in (await shop.web.get("/connections")).text and (await shop.ask("list_unpaid_customers"))[0])


async def test_hubspot_with_a_service_key(
    shop: Business, make_business: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = await make_business()
    check(
        (await shop.form("/connections/hubspot/key", key="pat-na1-" + "a" * 30)).status_code == 404, "not offered"
    )
    no_app = shop.settings.model_copy(update={"hubspot_client_id": ""})
    monkeypatch.setattr(shop.parts.connections, "_settings", no_app)
    await shop.form("/connections/hubspot/disconnect")
    check("Service key" in (await shop.web.get("/connections")).text)
    for wrong in ("rk_test_" + "a" * 30, "pat-short", "pat-na1-" + "a" * 30 + "\r\nX: y", "pat-na1-" + "c" * 30):
        check((await shop.form("/connections/hubspot/key", key=wrong)).status_code == 400, wrong)
    key = "pat-na2-" + shop.name.ljust(30, "0")
    refused = await shop.form("/connections/hubspot/key", key=key)
    check("did not accept this key" in refused.text and "saved access" not in refused.text)
    shop.world.accounts[key] = shop.data
    check((await shop.form("/connections/hubspot/key", key=key)).status_code == 302)
    shown = (await shop.web.get("/connections")).text
    check(key not in shown and "Service key ending in" in shown)
    shop.data["contacts"]["77"] = {"firstname": "Only", "lastname": "Here", "email": "only@example.test"}
    worked, text = await shop.ask("find_customers", words="only")
    check(worked and "only@example.test" in str(text), text)
    worked, text = await other.ask("find_customers", words="only")
    check(worked and "only@example.test" not in str(text), text)
    worked, asked = await shop.ask("request_new_customer", first_name="Nadia", email="n@example.test")
    check(worked, asked)
    await shop.decide(asked)
    check(await shop.result(asked) == "Done" and len(shop.data["contacts"]) == 2, "added once, through the key")
    shop.world.faults["hubspot:POST"] = [403]
    weak = await shop.form("/connections/hubspot/key", key=key)
    check(weak.status_code == 400 and "not allowed to read" in weak.text)
    del shop.world.accounts[key]  # the owner deletes the key in HubSpot
    before = sum(shop.world.calls.values())
    worked, text = await shop.ask("find_customers", words="only")
    check(not worked and "reconnect" in text, text)
    check(sum(shop.world.calls.values()) == before + 1, "a pasted key is never renewed")
    check("Needs connecting again" in (await shop.web.get("/connections")).text)


async def test_provider_access_is_renewed(shop: Business, database: dict[str, str]) -> None:
    shop.world.accounts = {k: v for k, v in shop.world.accounts.items() if not k.startswith(f"at-{shop.name}-")}
    box = Box(shop.settings.encryption_keys.get_secret_value())
    with psycopg.connect(database["owner"]) as conn:
        tenant = conn.execute("SELECT tenant_id FROM connector_user WHERE email = %s", (shop.email,)).fetchone()
        check(tenant)
        conn.execute("SELECT set_config('app.tenant', %s, true)", (str(tenant[0]),))  # type: ignore[index]
        rows = conn.execute(
            "SELECT provider, sealed FROM connector_connection WHERE provider <> 'stripe'"
        ).fetchall()
        for provider, sealed in rows:
            place = f"{tenant[0]}:{provider}"  # type: ignore[index]
            check(b"at-" not in bytes(sealed) and b"rt-" not in bytes(sealed))
            secret = box.open(sealed, place) | {"expires_at": time.time() - 1}
            conn.execute(
                "UPDATE connector_connection SET sealed = %s WHERE provider = %s",
                (box.seal(secret, place), provider),
            )
    check(
        (await shop.ask("find_customers", words="x"))[0]
        and (await shop.ask("list_bookings", first_day=soon()[:10]))[0]
    )


def test_sealed_values_belong_to_one_place_and_keys_can_change() -> None:
    old, new = (f"k{n}:" + base64.b64encode(secrets.token_bytes(32)).decode() for n in (1, 2))
    sealed = Box(old).seal({"a": 1}, "here")
    check(Box(f"{new},{old}").open(sealed, "here") == {"a": 1})
    for box, place in ((Box(old), "there"), (Box(new), "here")):
        with pytest.raises(Exception, match=r".*"):
            box.open(sealed, place)


# The front door


async def test_safe_headers_limits_and_health(shop: Business, settings: Settings) -> None:
    page = await shop.web.get("/")
    check(
        "default-src 'none'" in page.headers["content-security-policy"]
        and page.headers["cache-control"] == "no-store"
    )
    check((await shop.web.get("/", headers={"Host": "evil.example"})).status_code == 421)
    check((await shop.web.post("/signin", content=b"x" * 200_000)).status_code == 413)

    async def pieces() -> Any:
        for _ in range(30):
            yield b"x" * 10_000

    check((await shop.web.post("/register", content=pieces())).status_code in {400, 413})
    check((await shop.web.get("/healthz")).text == "ok" and (await shop.web.get("/readyz")).text == "ready")
    for path in ("/help", "/privacy", "/terms", "/signin", "/static/app.css"):
        check((await shop.web.get(path)).status_code == 200, path)
    check((await shop.web.get("/nothing")).status_code == 404)

    fewer = replace(
        shop.parts,
        settings=settings.model_copy(update={"page_rate": 3}),
        limits=Limits(),
        http=ProviderHttp(settings),
    )
    slow = build(fewer)
    async with (
        running(slow),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=slow), base_url=ORIGIN) as web,
    ):
        codes = [(await web.get("/help")).status_code for _ in range(5)]
    check(codes == [200, 200, 200, 429, 429], codes)


async def test_database_down_is_an_honest_error(shop: Business, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_: Any) -> None:
        raise OperationalError("no database")

    monkeypatch.setattr("django.db.backends.postgresql.base.DatabaseWrapper.get_new_connection", refuse)
    transport = httpx.ASGITransport(app=shop.app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url=ORIGIN) as web:
        check((await web.get("/healthz")).status_code == 200 and (await web.get("/readyz")).status_code == 503)
        page = await web.get("/home", headers={"Cookie": "session=" + "x" * 32})
        check(page.status_code == 500 and "went wrong on our side" in page.text and "Traceback" not in page.text)


async def test_activity_page_lists_everything(shop: Business) -> None:
    await shop.ask("find_customers", words="<b>rahim</b>")
    page = (await shop.web.get("/activity")).text
    check('<a href="/activity" aria-current="page">' in page, "the menu shows where you are")
    for text in ("Signed in", "Connected HubSpot", "Allowed access for Claude", "Searched customers: rahim"):
        check(text in page, text)
