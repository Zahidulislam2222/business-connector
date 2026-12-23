"""One test for each safety rule that nothing else would notice if it were removed."""

from __future__ import annotations

import asyncio
import base64
import io
import logging
import secrets
import time
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

import httpx
import psycopg
import pyotp
import pytest
from checks import check
from conftest import ORIGIN, PASSWORD, Business, in_thread, running, soon
from django.core.management import CommandError, call_command
from django.db import connections
from django.db.backends.postgresql.base import DatabaseWrapper
from django.utils import timezone
from fakes import Gate
from psycopg import sql
from test_changes import booking

from connector.actions import Actions, event_id
from connector.crypto import Box
from connector.limits import Limits
from connector.providers.http import ProviderHttp
from connector.settings import Settings
from server.asgi import build
from server.logs import SafeFormatter


def as_owner(database: dict[str, str], shop: Business, statement: Any, *values: Any, exact: bool = True) -> int:
    """Change stored data the way the app never could: as table owner, with the "exact" rule off if needed."""
    with psycopg.connect(database["owner"]) as conn:
        row = conn.execute("SELECT tenant_id FROM connector_user WHERE email = %s", (shop.email,)).fetchone()
        check(row)
        conn.execute("SELECT set_config('app.tenant', %s, true)", (str(row[0]),))  # type: ignore[index]
        if not exact:
            conn.execute("ALTER TABLE connector_action DISABLE TRIGGER keep_action_exact")
        count = conn.execute(statement, values).rowcount
        if not exact:
            conn.execute("ALTER TABLE connector_action ENABLE TRIGGER keep_action_exact")
    return count


async def exact_of(shop: Business, asked: dict[str, Any]) -> str:
    page = (await shop.web.get(f"/actions/{asked['action_id']}")).text
    return page.split('name="exact" value="')[1][:64]


async def approve_blind(shop: Business, asked: dict[str, Any], exact: str) -> httpx.Response:
    """Send the approval without opening the request first, as an old browser tab would."""
    return await shop.form(f"/actions/{asked['action_id']}/approve", exact=exact)


async def state(shop: Business, asked: dict[str, Any]) -> str:
    row = await in_thread(shop.parts.actions.get, await tenant(shop), UUID(asked["action_id"]))
    return str(row.state)


async def tenant(shop: Business) -> UUID:
    from connector.models import User

    user = await in_thread(User.objects.get, email=shop.email)
    return UUID(str(user.tenant_id))


# Approval


async def test_second_approval_for_the_same_time_waits_for_the_first(shop: Business) -> None:
    first = await booking(shop, "Rahim", soon(hour=10), minutes=60)
    second = await booking(shop, "Karim", soon(hour=10)[:-2] + "30", minutes=60)
    shop.world.faults["google:GET"] = [0.6, 0.6]  # both would see a free calendar
    answers = await asyncio.gather(shop.decide(first), shop.decide(second))
    check(sorted(a.status_code for a in answers) == [302, 409], [a.status_code for a in answers])
    check(len(shop.bookings()) == 1 and any("not finished yet" in a.text for a in answers))


async def test_an_old_tab_cannot_approve_an_expired_request(shop: Business, database: dict[str, str]) -> None:
    asked = await booking(shop)
    exact = await exact_of(shop, asked)
    past = "UPDATE connector_action SET expires_at = now() - interval '10 minutes' WHERE id = %s"
    check(as_owner(database, shop, past, asked["action_id"], exact=False) == 1)
    check((await approve_blind(shop, asked, exact)).status_code == 409 and not shop.bookings())


async def test_details_changed_inside_the_database_are_refused(shop: Business, database: dict[str, str]) -> None:
    asked = await booking(shop)
    exact = await exact_of(shop, asked)
    change = """UPDATE connector_action SET payload = payload || '{"title": "Somebody else"}' WHERE id = %s"""
    check(as_owner(database, shop, change, asked["action_id"], exact=False) == 1)
    check((await approve_blind(shop, asked, exact)).status_code == 409 and not shop.bookings())
    check(await state(shop, asked) == "waiting")


async def test_a_different_calendar_is_noticed(shop: Business) -> None:
    asked = await booking(shop)
    shop.data["calendars"] = {"another": {}}
    await shop.form("/connections/google/disconnect")
    check((await shop.connect("google")).status_code == 302)
    await shop.decide(asked)
    check(await shop.result(asked) == "Not done" and not shop.bookings(), await shop.result(asked))


# Sending once and checking


async def test_running_work_is_left_alone(shop: Business) -> None:
    asked = await booking(shop)
    shop.world.faults["google:POST"] = [gate := Gate()]
    sending = asyncio.create_task(shop.decide(asked))
    await gate.arrived.wait()
    await shop.parts.actions.settle()
    check(await state(shop, asked) == "sending", await state(shop, asked))
    gate.opened.set()
    await sending
    check(await state(shop, asked) == "done" and len(shop.bookings()) == 1)


async def test_a_fresh_doubt_is_not_judged_too_early(shop: Business) -> None:
    asked = await booking(shop)
    shop.world.faults["google:POST"] = ["lost_before"]
    await shop.decide(asked)
    await shop.parts.actions.settle()  # the request may still be on its way to Google
    check(await state(shop, asked) == "unsure")


async def test_work_that_takes_too_long_becomes_unsure(shop: Business) -> None:
    from connector.accounts import owner_of
    from connector.models import User

    asked = await booking(shop)
    short = Actions(shop.parts.connections, shop.settings.model_copy(update={"action_deadline": 0.3}))
    owner = await in_thread(lambda: owner_of(User.objects.select_related("tenant").get(email=shop.email)))
    shop.world.faults["google:POST"] = [2.0]
    begin = time.monotonic()
    await short.approve(owner, UUID(asked["action_id"]), await exact_of(shop, asked))
    check(time.monotonic() - begin < 1.5 and await state(shop, asked) == "unsure", await state(shop, asked))


@pytest.mark.parametrize(("status", "wanted"), [("confirmed", "done"), ("cancelled", "unsure")])
async def test_google_already_has_this_booking(shop: Business, status: str, wanted: str) -> None:
    asked = await booking(shop)
    [events] = shop.data["calendars"].values()
    new_id = event_id(UUID(asked["action_id"]))
    other_time = {"dateTime": soon(20) + ":00+06:00"}
    events[new_id] = {"id": new_id, "status": status, "etag": "x", "start": other_time, "end": other_time}
    await shop.decide(asked)
    check(await state(shop, asked) == wanted, await state(shop, asked))


async def test_one_broken_connection_does_not_stop_the_others(
    make_business: Any, database: dict[str, str]
) -> None:
    broken, fine = await make_business(), await make_business()
    for shop in (broken, fine):
        asked = await booking(shop)
        shop.world.faults["google:POST"] = ["lost_after"]
        await shop.decide(asked)
    check(as_owner(database, broken, "UPDATE connector_connection SET sealed = 'nonsense'") == 3)
    await fine.parts.actions.settle(everything=True)
    check(await state(fine, asked) == "done")
    with pytest.raises(CommandError, match="Keep the old keys"):  # and changing keys says which one is broken
        await in_thread(call_command, "reseal")
    as_owner(database, broken, "DELETE FROM connector_connection")


async def test_owner_can_close_what_cannot_be_checked(shop: Business, database: dict[str, str]) -> None:
    asked = await booking(shop)
    shop.world.faults["google:POST"] = ["lost_after"]
    await shop.decide(asked)
    page = f"/actions/{asked['action_id']}"
    check((await shop.form(page + "/close", happened="yes")).status_code == 409, "too early")
    older = "UPDATE connector_action SET decided_at = now() - interval '10 minutes' WHERE id = %s"
    as_owner(database, shop, older, asked["action_id"])
    check("It did not happen" in (await shop.web.get(page)).text)
    check((await shop.form(page + "/close", page=page, happened="no")).status_code == 302)
    check(await state(shop, asked) == "failed")
    check((await shop.form(page + "/close", happened="yes")).status_code == 409)


# Separation, sessions and keys


async def test_an_owner_sees_only_their_own_claude(shop: Business, make_business: Any) -> None:
    other = await make_business(connected=False)
    pages = [(await b.web.get("/connections")).text for b in (shop, other)]
    grants = [page.split('action="/claude/')[1][:36] for page in pages]
    check(grants[0] not in pages[1] and grants[1] not in pages[0])


async def test_an_unused_session_ends_after_an_hour(shop: Business, monkeypatch: pytest.MonkeyPatch) -> None:
    check((await shop.web.get("/home")).status_code == 200)
    later = timezone.now() + timezone.timedelta(minutes=61)
    with monkeypatch.context() as patch:
        patch.setattr("connector.sessions.timezone.now", lambda: later)
        check((await shop.web.get("/home")).status_code == 302)


async def test_a_new_sign_in_ends_claudes_earlier_access(shop: Business) -> None:
    link = "/welcome/" + await in_thread(shop.parts.accounts.invite, "Again", shop.email, "Asia/Dhaka")
    check((await shop.rpc("tools/list")).status_code == 200, "the link alone changes nothing")
    waiting_code, verifier = await shop.ask_code()  # allowed just before, not used yet
    code = pyotp.TOTP((await shop.web.get(link)).text.split("<code>")[1][:32]).now()
    done = await shop.form(link, page=link, password=PASSWORD, again=PASSWORD, code=code)
    check(done.status_code == 200 and (await shop.rpc("tools/list")).status_code == 401)
    check("invalid_grant" in (await shop.swap_refresh(shop.refresh)).text)
    late = (await shop.swap_code(waiting_code, verifier)).json()
    check(
        "access_token" not in late or (await shop.rpc("tools/list", token=late["access_token"])).status_code == 401
    )


async def test_changing_the_encryption_key(shop: Business, monkeypatch: pytest.MonkeyPatch) -> None:
    import connector.management.commands.reseal as command
    from connector.models import ClaudeClient, User

    old = shop.settings.encryption_keys.get_secret_value()
    new = "n1:" + base64.b64encode(secrets.token_bytes(32)).decode()

    def use(keys: str) -> None:
        value = shop.settings.model_copy(update={"encryption_keys": type(shop.settings.encryption_keys)(keys)})
        monkeypatch.setattr(command, "VALUES", value)

    use(f"{new},{old}")
    await in_thread(call_command, "reseal")
    try:
        user = await in_thread(User.objects.get, email=shop.email)
        client = await in_thread(ClaudeClient.objects.get, pk=shop.client_id)
        only_new = Box(new)
        check(only_new.open(bytes(user.totp_sealed), f"totp:{user.pk}")["secret"] == shop.secret)
        check(only_new.open(bytes(client.sealed), f"client:{client.pk}")["client_name"] == "Claude")
    finally:
        use(f"{old},{new}")
        await in_thread(call_command, "reseal")
    check((await shop.ask("find_customers", words="x"))[0], "connections open again with the earlier key")


async def test_a_renewal_cannot_overwrite_a_new_connection(shop: Business, database: dict[str, str]) -> None:
    connections, place = shop.parts.connections, await tenant(shop)
    old = await in_thread(connections._load, place, "hubspot")
    await in_thread(connections._renewed, place, "hubspot", old | {"expires_at": 0})
    second = shop.world.account(shop.name + "second")
    shop.world.faults["hubspot:POST"] = [gate := Gate()]  # the renewal of the first account is slow
    asking = asyncio.create_task(shop.ask("find_customers", words="x"))
    await gate.arrived.wait()
    leaving = asyncio.create_task(shop.form("/connections/hubspot/disconnect"))  # it waits for the renewal
    await asyncio.sleep(0.2)
    gate.opened.set()
    await leaving
    first_name, shop.name = shop.name, second["name"]
    try:
        check((await shop.connect("hubspot")).status_code == 302)
    finally:
        shop.name = first_name
    await asking
    kept = await in_thread(connections._load, place, "hubspot")
    check(kept["refresh_token"] == "rt-" + second["name"], "the first account must not come back")


async def test_a_late_refusal_does_not_break_a_new_connection(shop: Business) -> None:
    shop.world.faults["hubspot:POST"] = [gate := Gate()]
    old = [k for k, v in shop.world.accounts.items() if k.startswith(f"at-{shop.name}-") and v is shop.data]
    asking = asyncio.create_task(shop.ask("find_customers", words="x"))
    await gate.arrived.wait()
    await shop.form("/connections/hubspot/disconnect")
    check((await shop.connect("hubspot")).status_code == 302)
    for key in old:
        del shop.world.accounts[key]
    gate.opened.set()
    worked, text = await asking
    check(not worked and "reconnect" in text, text)
    check((await shop.ask("find_customers", words="x"))[0], "the new connection still works")


async def test_claude_registers_again_after_a_lost_key(shop: Business) -> None:
    from connector.models import ClaudeClient

    await in_thread(ClaudeClient.objects.filter(pk=shop.client_id).update, sealed=b"gone:" + b"x" * 40)
    check((await shop.swap_refresh(shop.refresh)).status_code == 401, "unknown client, not an error of ours")


def remove(email: str, *words: str, owner_url: str = "") -> str:
    """Run the command with the app's own database account, or with the table owner's as the server guide says."""
    usual, out = connections["default"], io.StringIO()
    if owner_url:
        parts = urlsplit(owner_url)
        other = {**usual.settings_dict, "USER": parts.username, "PASSWORD": parts.password, "OPTIONS": {}}
        connections["default"] = DatabaseWrapper(other, "default")
    try:
        call_command("remove_business", "--email", email, *words, stdout=out)
    finally:
        connections["default"].close()
        connections["default"] = usual
    return out.getvalue()


async def test_removing_a_business_removes_everything(
    shop: Business, make_business: Any, database: dict[str, str]
) -> None:
    other = await make_business()
    await shop.decide(await booking(shop))
    await booking(other)
    place = await tenant(shop)
    counted = await in_thread(remove, shop.email)
    check("Nothing was removed" in counted and "Action: 1" in counted, counted)
    with pytest.raises(CommandError, match="table owner's database account"):
        await in_thread(remove, shop.email, "--confirm")
    check((await shop.web.get("/activity")).status_code == 200, "a refused removal changes nothing")
    done = await in_thread(remove, shop.email, "--confirm", owner_url=database["owner"])
    check("Removed." in done, done)
    with psycopg.connect(database["admin"].rsplit("/", 1)[0] + "/" + database["name"]) as conn:
        for table in ("activity", "action", "bookingcalendar", "connection", "grant", "user"):
            left = conn.execute(
                sql.SQL("SELECT count(*) FROM {} WHERE tenant_id = %s").format(
                    sql.Identifier("connector_" + table)
                ),
                (place,),
            ).fetchone()
            check(left == (0,), table, left)
    check((await shop.web.get("/home")).status_code == 302 and (await shop.rpc("tools/list")).status_code == 401)
    check((await other.web.get("/home")).status_code == 200 and (await other.ask("list_requests"))[0])


def test_addresses_are_forgotten_after_a_minute(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [1000.0]
    monkeypatch.setattr("connector.limits.time.monotonic", lambda: clock[0])
    limits = Limits()
    check(limits.allow("page", "first", 1) and not limits.allow("page", "first", 1))
    clock[0] += 59
    limits.forget()
    check(("page", "first") in limits._seen, "still limited")
    clock[0] += 2
    limits.forget()
    check(not limits._seen and limits.allow("page", "first", 1), "forgotten, and its full minute is back")


# Many people, and what is written down


async def test_many_pages_at_once(shop: Business) -> None:
    pages = await asyncio.gather(*(shop.web.get("/home") for _ in range(40)))
    check({p.status_code for p in pages} == {200}, [p.status_code for p in pages])


async def test_dead_database_connections_are_replaced(shop: Business, database: dict[str, str]) -> None:
    await asyncio.gather(*(shop.web.get("/home") for _ in range(6)))  # so that several connections are open
    with psycopg.connect(database["admin"], autocommit=True) as conn:
        ended = conn.execute(
            "SELECT pg_terminate_backend(pid) FROM (SELECT pid FROM pg_stat_activity "
            "WHERE datname = %s AND usename = 'connector_app' LIMIT 2) AS two",
            (database["name"],),
        ).fetchall()
    check(len(ended) == 2, ended)
    pages = [(await shop.web.get("/home")).status_code for _ in range(8)]
    check(pages == [200] * 8, pages)


async def test_slow_providers_do_not_block_other_owners(shop: Business, make_business: Any) -> None:
    other = await make_business(connected=False)
    asked = [await booking(shop, f"P{n}", soon(6, n), minutes=30) for n in range(15)]
    shop.world.faults["google:GET"] = [1.5] * 15
    slow = [asyncio.create_task(shop.decide(a)) for a in asked]
    await asyncio.sleep(0.7)
    begin = time.monotonic()
    check(
        (await other.web.get("/home")).status_code == 200 and time.monotonic() - begin < 1,
        time.monotonic() - begin,
    )
    check({(await task).status_code for task in slow} == {302} and len(shop.bookings()) == 15)


async def test_guessing_tokens_is_limited(shop: Business, settings: Settings) -> None:
    from dataclasses import replace

    few = settings.model_copy(update={"page_rate": 3})
    front = build(replace(shop.parts, settings=few, limits=Limits(), http=ProviderHttp(settings)))
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    headers = {"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-11-25"}
    async with (
        running(front),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=front), base_url=ORIGIN) as web,
    ):
        good = {**headers, "Authorization": "Bearer " + shop.token}
        accepted = [(await web.post("/mcp", json=body, headers=good)).status_code for _ in range(6)]
        guesses = [(await web.post("/mcp", json=body, headers=headers)).status_code for _ in range(5)]
        ready = [(await web.get("/readyz")).status_code for _ in range(5)]
        still = (await web.post("/mcp", json=body, headers=good)).status_code
    check(accepted == [200] * 6 and guesses == [401, 401, 401, 429, 429], accepted, guesses)
    check(still == 200, "somebody else's bad calls from a shared address must not stop a good connection")
    check(ready == [200, 200, 200, 429, 429], ready)


async def test_invitation_links_never_reach_the_log(shop: Business) -> None:
    lines: list[str] = []

    class Keep(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            lines.append(self.format(record))

    keep = Keep()
    keep.setFormatter(SafeFormatter("%(message)s"))
    logging.getLogger().addHandler(keep)
    try:
        token = await in_thread(shop.parts.accounts.invite, "Again", shop.email, "Asia/Dhaka")
        link = "/welcome/" + token
        wrong = await shop.form(link, page=link, password=PASSWORD, again=PASSWORD, code="000000")
        check(wrong.status_code == 400)
        await shop.web.post(link, data={})
    finally:
        logging.getLogger().removeHandler(keep)
    check(any("/welcome/-" in line for line in lines) and not any(token in line for line in lines), lines)
