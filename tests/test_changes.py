"""Changes: only the owner approves, only the exact action, only once, and never a wrong claim of success."""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any

import psycopg
import pytest
from checks import check
from conftest import Business, soon


async def booking(shop: Business, name: str = "Rahim", start: str | None = None, **more: Any) -> dict[str, Any]:
    person = shop.add_contact(name, "Uddin")
    worked, answer = await shop.ask("request_booking", customer_id=person, start=start or soon(), **more)
    check(worked, answer)
    return dict(answer)


async def test_nothing_happens_before_approval_and_then_exactly_that(shop: Business) -> None:
    before = len(shop.world.writes)
    asked = await booking(shop, minutes=45, service="Haircut", note="Prefers <b>tea</b>")
    check(asked["state"] == "Waiting for the owner" and "/actions/" in asked["approve_or_refuse_here"], asked)
    check(len(shop.world.writes) == before and not shop.bookings())

    page = (await shop.web.get(f"/actions/{asked['action_id']}")).text
    for text in ("Rahim Uddin - Haircut", "3:00 PM to 3:45 PM (Asia/Dhaka)", "Prefers tea", "Yes, do it"):
        check(text in page, text)

    done = await shop.decide(asked)
    check(done.status_code == 302 and await shop.result(asked) == "Done", done.text)
    [event] = shop.bookings()
    check(event["summary"] == "Rahim Uddin - Haircut" and event["description"] == "Prefers tea", event)
    begin, end = (datetime.fromisoformat(event[k]["dateTime"]) for k in ("start", "end"))
    check(begin.isoformat() == soon() + ":00+06:00" and (end - begin).seconds == 45 * 60, event)


async def test_the_model_has_no_way_to_approve(shop: Business) -> None:
    tools = (await shop.rpc("tools/list")).json()["result"]["tools"]
    names = {tool["name"] for tool in tools}
    check(
        not [
            n
            for n in names
            if any(w in n for w in ("approve", "confirm", "charge", "refund", "transfer", "delete"))
        ],
        names,
    )
    asked = await booking(shop)
    headers = {"Authorization": "Bearer " + shop.token, "Origin": "http://localhost:8400"}
    shop.web.cookies.clear()
    tried = await shop.web.post(f"/actions/{asked['action_id']}/approve", headers=headers, data={"exact": "x"})
    check(tried.status_code == 403 and not shop.bookings(), tried.status_code)


async def test_wrong_or_changed_details_are_refused(shop: Business) -> None:
    asked = await booking(shop)
    wrong = await shop.decide(asked, exact="0" * 64)
    check(wrong.status_code == 409 and not shop.bookings(), wrong.text)
    check(await shop.result(asked) == "Waiting for the owner")


async def test_refused_stays_refused(shop: Business) -> None:
    asked = await booking(shop)
    shown = (await shop.web.get(f"/actions/{asked['action_id']}")).text
    exact = shown.split('name="exact" value="')[1][:64]
    check((await shop.decide(asked, "refuse")).status_code == 302)
    check((await shop.decide(asked, "approve", exact)).status_code == 409 and not shop.bookings())
    check(await shop.result(asked) == "Refused by the owner")


async def test_expired_requests_cannot_be_approved(shop: Business, database: dict[str, str]) -> None:
    asked = await booking(shop)
    with psycopg.connect(shop.settings.database_url.get_secret_value()) as conn:
        tenant = conn.execute("SELECT tenant_id FROM connector_user WHERE email = %s", (shop.email,)).fetchone()
        check(tenant)
        conn.execute("SELECT set_config('app.tenant', %s, true)", (str(tenant[0]),))  # type: ignore[index]
        with pytest.raises(psycopg.errors.RaiseException):  # even the expiry of a stored action is fixed
            conn.execute("UPDATE connector_action SET expires_at = now() WHERE id = %s", (asked["action_id"],))
    exact = (await shop.web.get(f"/actions/{asked['action_id']}")).text.split('name="exact" value="')[1][:64]
    with psycopg.connect(database["owner"]) as conn:  # only the table owner can switch that rule off
        conn.execute("SELECT set_config('app.tenant', %s, true)", (str(tenant[0]),))  # type: ignore[index]
        conn.execute("ALTER TABLE connector_action DISABLE TRIGGER keep_action_exact")
        moved = conn.execute(
            "UPDATE connector_action SET expires_at = now() - interval '10 minutes' WHERE id = %s",
            (asked["action_id"],),
        )
        check(moved.rowcount == 1)
        conn.execute("ALTER TABLE connector_action ENABLE TRIGGER keep_action_exact")
    late = await shop.decide(asked, exact=exact)
    check(late.status_code == 409 and not shop.bookings(), late.text)
    check(await shop.result(asked) == "Expired without approval")


async def test_asking_twice_gives_one_request_and_many_clicks_one_booking(shop: Business) -> None:
    person = shop.add_contact("Karim")
    answers = await asyncio.gather(
        *(shop.ask("request_booking", customer_id=person, start=soon()) for _ in range(8))
    )
    check(len({answer["action_id"] for _, answer in answers}) == 1, answers)
    asked = answers[0][1]
    clicks = await asyncio.gather(*(shop.decide(asked) for _ in range(8)))
    check(sorted(c.status_code for c in clicks) == [302] + [409] * 7, [c.status_code for c in clicks])
    check(len(shop.bookings()) == 1)


async def test_two_approvals_cannot_take_the_same_time(shop: Business) -> None:
    first = await booking(shop, "Rahim", soon(hour=10), minutes=60)
    second = await booking(shop, "Karim", soon(hour=10)[:-2] + "30", minutes=60)
    await asyncio.gather(shop.decide(first), shop.decide(second))
    check(len(shop.bookings()) == 1)
    left = first if await shop.result(second) == "Done" else second
    await shop.decide(left)
    check(len(shop.bookings()) == 1 and await shop.result(left) != "Done", await shop.result(left))
    worked, text = await shop.ask(
        "request_booking", customer_id=shop.add_contact("Late"), start=soon(hour=10)[:-2] + "30"
    )
    check(not worked and "already taken" in text, text)


@pytest.mark.parametrize(
    ("fault", "state", "after", "count"),
    [
        ("lost_after", "Not sure yet", "Done", 1),
        ("lost_before", "Not sure yet", "Not done", 0),
        ("garbage", "Not sure yet", "Not done", 0),
        (500, "Not sure yet", "Not done", 0),
        ("down", "Not done", "Not done", 0),
        (429, "Not done", "Not done", 0),
        (403, "Not done", "Not done", 0),
    ],
)
async def test_lost_answers_are_checked_and_never_sent_again(
    shop: Business, fault: Any, state: str, after: str, count: int
) -> None:
    asked = await booking(shop)
    shop.world.faults["google:POST"] = [fault]
    sent = shop.world.calls["google:POST"]
    await shop.decide(asked)
    check(await shop.result(asked) == state, await shop.result(asked))
    if state == "Not sure yet":
        same = await shop.ask("request_booking", customer_id="100", start=soon())
        check(count == 1 or same[1]["action_id"] == asked["action_id"], same)
    await shop.parts.actions.settle(everything=True)
    check(await shop.result(asked) == after and len(shop.bookings()) == count, await shop.result(asked))
    check(shop.world.calls["google:POST"] == sent + 1)


async def test_uncertain_stays_uncertain_while_the_tool_is_down(shop: Business) -> None:
    asked = await booking(shop)
    shop.world.faults["google:POST"] = ["lost_after"]
    await shop.decide(asked)
    shop.world.faults["google:GET"] = ["down"] * 2
    await shop.parts.actions.settle(everything=True)
    check(await shop.result(asked) == "Not sure yet")
    other = await booking(shop, "Other", soon(hour=18))
    check((await shop.decide(other)).status_code == 302 and await shop.result(other) == "Done")
    await shop.parts.actions.settle(everything=True)
    check(await shop.result(asked) == "Done" and len(shop.bookings()) == 2)


async def test_work_cut_off_by_a_restart_is_checked(shop: Business, database: dict[str, str]) -> None:
    asked = await booking(shop)
    with psycopg.connect(database["owner"]) as conn:
        row = conn.execute("SELECT tenant_id, id FROM connector_user WHERE email = %s", (shop.email,)).fetchone()
        check(row)
        conn.execute("SELECT set_config('app.tenant', %s, true)", (str(row[0]),))  # type: ignore[index]
        conn.execute(
            "UPDATE connector_action SET state = 'sending', decided_by_id = %s, "
            "decided_at = now() - interval '2 minutes' WHERE id = %s",
            (row[1], asked["action_id"]),  # type: ignore[index]
        )
    await shop.parts.actions.settle()
    check(await shop.result(asked) == "Not done" and not shop.bookings(), await shop.result(asked))


async def test_cancel_needs_approval_and_the_same_version(shop: Business) -> None:
    await shop.decide(await booking(shop))
    [event] = shop.bookings()
    worked, asked = await shop.ask("request_booking_cancellation", booking_id=event["id"])
    check(worked and len(shop.bookings()) == 1, asked)
    event["etag"] = '"changed by hand"'
    await shop.decide(asked)
    check(await shop.result(asked) == "Not done" and len(shop.bookings()) == 1)
    _, again = await shop.ask("request_booking_cancellation", booking_id=event["id"])
    await shop.decide(again)
    check(await shop.result(again) == "Done" and not shop.bookings())
    worked, text = await shop.ask("request_booking_cancellation", booking_id=event["id"])
    check(not worked and "no such booking" in text, text)


async def test_new_customer(shop: Business) -> None:
    worked, asked = await shop.ask("request_new_customer", first_name="Nadia", email="NADIA@Example.test")
    check(worked and not shop.data["contacts"], asked)
    shop.world.faults["hubspot:POST"] = ["lost_after"]
    await shop.decide(asked)
    check(await shop.result(asked) == "Not sure yet")
    await shop.parts.actions.settle(everything=True)
    check(await shop.result(asked) == "Done" and len(shop.data["contacts"]) == 1)
    worked, text = await shop.ask("request_new_customer", first_name="Nadia", email="nadia@example.test")
    check(not worked and "already exists" in text, text)
    worked, text = await shop.ask("request_new_customer", first_name="Bad", email="not an email")
    check(not worked, text)


async def test_customer_added_by_someone_else_meanwhile(shop: Business) -> None:
    _, asked = await shop.ask("request_new_customer", first_name="Nadia", email="n@example.test")
    shop.add_contact("Nadia", "", "n@example.test")
    await shop.decide(asked)
    check(await shop.result(asked) == "Not done" and len(shop.data["contacts"]) == 1)


async def test_limits_and_impossible_times(shop: Business, make_business: Any) -> None:
    person = shop.add_contact("Rahim")
    for start in ("2020-01-01T10:00", "2099-01-01T10:00", soon() + ":30"):
        worked, text = await shop.ask("request_booking", customer_id=person, start=start)
        check(not worked, start, text)
    for hour in range(20):
        worked, text = await shop.ask("request_booking", customer_id=person, start=soon(4, hour))
        check(worked, text)
    worked, text = await shop.ask("request_booking", customer_id=person, start=soon(5))
    check(not worked and "already waiting" in text, text)

    london = await make_business(timezone="Europe/London")
    skipped = "2027-03-28T01:30"  # the clocks go from 01:00 to 02:00 on this day
    worked, text = await london.ask("request_booking", customer_id=london.add_contact("Ann"), start=skipped)
    check(not worked and "does not exist" in text, text)


async def test_reading_only_access_cannot_ask_for_changes(make_business: Any) -> None:
    reader = await make_business(may_request=False)
    person = reader.add_contact("Rahim")
    check((await reader.ask("find_customers", words="rahim"))[0])
    worked, text = await reader.ask("request_booking", customer_id=person, start=soon())
    check(not worked and "reading only" in text, text)
