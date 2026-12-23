"""Records, quotes, invoices and credit notes: the server decides prices, sums and numbers, and issues once."""

from __future__ import annotations

import asyncio
import re
from decimal import Decimal
from typing import Any
from uuid import uuid4

import psycopg
import pytest
from apps import App
from checks import check
from conftest import Business
from test_rules import as_owner

from connector.settings import Settings


@pytest.fixture
async def phone(shop: Business) -> App:
    return await (await App(shop).sign_in()).ready()


@pytest.fixture
async def pc(shop: Business, phone: App) -> App:
    """A second device of the same owner."""
    other = await App(shop, "windows").sign_in()
    other.rate, other.tap, other.hour, other.anna = phone.rate, phone.tap, phone.hour, phone.anna
    return other


async def pdf_of(phone: App, document: dict[str, Any]) -> bytes:
    await phone.shop.parts.jobs.idle()
    fresh = await phone.do("GET", f"/documents/{document['id']}")
    check(fresh["pdf_id"], fresh)
    answer = await phone.send("GET", f"/files/{fresh['pdf_id']}")
    check(answer.status_code == 200, answer.text)
    return answer.content


# Simple records


async def test_the_same_change_twice_is_once(phone: App) -> None:
    body = {"version": 0, "name": "Ben Shaw", "email": "ben@example.test"}
    path = f"/customers/{uuid4()}"
    first, again = await phone.do("PUT", path, body), await phone.do("PUT", path, body)
    check(first == again and first["version"] == 1, again)
    changed = await phone.do("PUT", path, body | {"version": 1, "phone": "0113 496 0000"})
    check(changed["version"] == 2)
    check(await phone.do("PUT", path, body | {"version": 1, "phone": "0113 496 0000"}) == changed)


async def test_an_old_version_is_never_overwritten_silently(phone: App, pc: App) -> None:
    path, body = f"/customers/{phone.anna}", {"version": 1, "name": "Anna Cole", "address": "New address"}
    await phone.do("PUT", path, body)
    answer = await pc.do("PUT", path, body | {"address": "Another address"}, 409)
    check(answer["error"] == "changed_elsewhere", answer)
    check(answer["current"]["customer"]["address"] == "New address", answer)  # both versions can be shown
    await phone.do("POST", path + "/remove")
    check((await pc.do("PUT", path, body | {"version": 2}, 410))["error"] == "removed_elsewhere")


async def test_fields_are_checked_and_unknown_ones_refused(phone: App) -> None:
    path = f"/customers/{uuid4()}"
    for wrong in (
        {"name": ""},
        {"name": "x" * 121},
        {"name": "A", "email": "no address"},
        {"name": "A", "tenant_id": str(uuid4())},
        {"name": "A", "version": -1},
    ):
        answer = await phone.do("PUT", path, {"version": 0} | wrong, 422)
        check(answer["error"] == "check_fields" and "input" not in str(answer), answer)
    cleaned = await phone.do("PUT", path, {"version": 0, "name": "  Zoë\u202e  K. "})
    check(cleaned["name"] == "Zoë K.", cleaned)


async def test_a_tax_rate_in_use_stays(phone: App) -> None:
    check((await phone.do("POST", f"/tax-rates/{phone.rate}/remove", None, 409))["error"] == "in_use")


# Drafts


async def test_the_server_looks_up_the_price(phone: App) -> None:
    made = await phone.draft(lines=[phone.line(phone.tap, "2", price=1), phone.line(phone.hour, "1.5", price=1)])
    check([line["price"] for line in made["lines"]] == [8950, 4500], made)
    check((made["net"], made["tax"], made["total"]) == (24650, 4930, 29580), made)
    check(made["missing"] == [] and re.fullmatch("[0-9a-f]{64}", made["fingerprint"]))


async def test_a_line_keeps_its_price_until_the_owner_takes_the_new_one(phone: App) -> None:
    made = await phone.draft()
    line = made["lines"][0]
    price = {"version": 1, "name": "Kitchen tap", "unit": "each", "price": 9900, "tax_rate_id": phone.rate}
    await phone.do("PUT", f"/prices/{phone.tap}", price)
    seen = await phone.do("GET", f"/documents/{made['id']}")
    check(seen["lines"][0]["price"] == 8950 and seen["lines"][0]["newer_price"] == 9900, seen)
    kept = phone.line(phone.tap, "3", id=line["id"])
    made = await phone.draft(made["id"], 1, lines=[kept])
    check(made["lines"][0]["price"] == 8950, made)
    made = await phone.draft(made["id"], 2, lines=[kept | {"take_list_price": True}])
    check(made["lines"][0]["price"] == 9900 and made["lines"][0]["newer_price"] is None, made)


async def test_two_devices_on_one_draft(phone: App, pc: App) -> None:
    made = await phone.draft(about="First")
    await phone.draft(made["id"], 1, about="On the phone")
    body = {"version": 1, "kind": "quote", "customer_id": phone.anna, "about": "On the PC", "days": 30}
    answer = await pc.do("PUT", f"/documents/{made['id']}", body | {"lines": [phone.line(phone.tap)]}, 409)
    check(answer["error"] == "changed_elsewhere", answer)
    check((await pc.do("GET", f"/documents/{made['id']}"))["about"] == "On the phone")


async def test_letters_without_a_picture_are_named_before_issuing(phone: App) -> None:
    anna = {"version": 1, "name": "Anna 👍", "address": "9 High Street"}
    await phone.do("PUT", f"/customers/{phone.anna}", anna)
    made = await phone.draft(about="Tap → sink")
    check(made["missing"] == ["letters_not_printable"] and set(made["cannot_print"]) == {"👍", "→"}, made)
    check((await phone.issue(made, 422))["error"] == "not_ready")
    page = await phone.shop.web.get(f"/documents/{made['id']}")
    check("cannot print these letters" in page.text and "👍" in page.text, page.text)
    await phone.do("PUT", f"/customers/{phone.anna}", anna | {"version": 2, "name": "Zoë আনা"})
    made = await phone.draft(made["id"], 1, about="Tap \u2013 sink, 1½ m²")
    await pdf_of(phone, await phone.issue(made))


def test_the_list_of_letters_is_what_the_pdf_maker_can_print(monkeypatch: pytest.MonkeyPatch) -> None:
    import typst

    from paperwork import paper
    from paperwork.letters import not_printable

    def data(text: str) -> dict[str, Any]:
        rows = {"facts": [["Number", "1"]], "columns": ["Item", "Quantity", "Unit price", "Amount"], "sums": []}
        return rows | {
            "heading": "Quote 1",
            "title": "Quote",
            "to_label": "Quote for",
            "business": {"name": text, "lines": [text]},
            "customer": {"name": text, "lines": []},
            "about": text,
            "lines": [[text, "1", "£1.00", "£1.00"]],
            "total": ["Total", "£1.00"],
            "parts": [["Notes", text]],
        }

    standards = []
    real = typst.compile

    def compile_(*values: Any, **more: Any) -> Any:
        standards.append(more.get("pdf_standards"))
        return real(*values, **more)

    monkeypatch.setattr(paper.typst, "compile", compile_)
    good = "Zoë £€½²°é\u2013—“”•… আনা ক্ষ żółć ß Ω Ж"
    check(not_printable(good) == [])
    check(paper.make_pdf(data(good)).startswith(b"%PDF-") and standards == ["ua-1"], standards)
    for letter in "✓→★≥👍中ع":
        standards.clear()
        check(not_printable({"a": [letter + letter]}) == [letter], letter)
        # An issued document gets its paper in any case, then without the accessible standard.
        check(paper.make_pdf(data(letter)).startswith(b"%PDF-") and standards == ["ua-1", None], letter, standards)


async def test_a_draft_with_gaps_can_be_saved_but_not_issued(phone: App) -> None:
    line = {"id": str(uuid4()), "name": "Something else", "quantity": "1", "price_from": "none"}
    made = await phone.draft(customer_id=None, lines=[line])
    check(set(made["missing"]) == {"line_without_price", "no_customer"} and not made["complete"], made)
    answer = await phone.issue(made, 422)
    check(answer["error"] == "not_ready" and set(answer["missing"]) == set(made["missing"]), answer)


async def test_what_a_document_refuses(phone: App) -> None:
    line = phone.line(phone.tap)
    for values, code in (
        ({"lines": [phone.line(str(uuid4()))]}, "unknown_item"),
        ({"lines": [line | {"tax_rate_id": str(uuid4())}]}, "unknown_tax_rate"),
        ({"lines": [line | {"price_from": "typed", "price": None}]}, "price_missing"),
        ({"lines": [line, line]}, "id_taken"),
        ({"customer_id": str(uuid4())}, "unknown_customer"),
        ({"lines": [line | {"id": str(uuid4())} for _ in range(101)]}, "too_many_lines"),
        ({"lines": [line | {"quantity": "0"}]}, "check_fields"),
        ({"lines": [line | {"quantity": "1.2345"}]}, "check_fields"),
        ({"lines": [line | {"quantity": 1.5}]}, "check_fields"),
        ({"kind": "credit_note"}, "check_fields"),
    ):
        body = {"version": 0, "kind": "quote", "customer_id": phone.anna, "days": 30, "lines": [line]} | values
        check((await phone.do("PUT", f"/documents/{uuid4()}", body, 422))["error"] == code, code)


# Issuing


async def test_issuing_gives_a_number_and_a_paper(phone: App) -> None:
    issued = await phone.issue(await phone.draft())
    check(issued["number"] == "Q-0001" and issued["state"] == "issued", issued)
    check(issued["customer"]["name"] == "Anna Cole" and issued["due_on"] > issued["issued_on"], issued)
    paper = await pdf_of(phone, issued)
    check(paper.startswith(b"%PDF-"))
    second = await phone.issue(await phone.draft(about="Second"))
    check(second["number"] == "Q-0002")


async def test_a_token_alone_cannot_issue(phone: App) -> None:
    made = await phone.draft()
    path, good = f"/documents/{made['id']}/issue", phone.approval("issue", made["id"], made["fingerprint"])
    other = await phone.draft(about="Another")
    for wrong in (
        good | {"signature": ""},
        good | {"key": str(uuid4())},
        phone.approval("details", made["id"], made["fingerprint"]),
        phone.approval("issue", other["id"], made["fingerprint"]),
        App(phone.shop).approval("issue", made["id"], made["fingerprint"]),
    ):
        check((await phone.do("POST", path, {"approval": wrong}, 403))["error"] == "approval_not_valid", wrong)
    check((await phone.do("GET", f"/documents/{made['id']}"))["state"] == "draft")


async def test_a_device_without_an_approval_key_uses_the_web_page(phone: App) -> None:
    plain = await App(phone.shop, "windows", approves=False).sign_in()
    made = await phone.draft()
    body = {"approval": plain.approval("issue", made["id"], made["fingerprint"])}
    answer = await plain.do("POST", f"/documents/{made['id']}/issue", body, 403)
    check(answer["error"] == "use_web_page" and answer["page"].endswith(f"/documents/{made['id']}"), answer)
    page = f"/documents/{made['id']}"
    shown = await phone.shop.web.get(page)
    check("Kitchen tap" in shown.text and "£107.40" in shown.text and "Anna Cole" in shown.text, shown.text)
    check((await phone.shop.form(page + "/issue", page=page, exact="0" * 64)).status_code == 409)
    done = await phone.shop.form(page + "/issue", page=page, exact=made["fingerprint"])
    check(done.status_code == 302 and (await plain.do("GET", page))["number"] == "Q-0001", done.text)


async def test_what_was_shown_is_what_is_issued(phone: App) -> None:
    """Every change after the look makes the approval worthless: the draft, the customer or the own details."""
    made = await phone.draft()
    await phone.draft(made["id"], 1, about="Changed", lines=[phone.line(phone.tap, "2")])
    check((await phone.issue(made, 409))["error"] == "changed_elsewhere")
    fresh = await phone.do("GET", f"/documents/{made['id']}")
    anna = {"version": 1, "name": "Anna Cole", "address": "Somewhere else"}
    await phone.do("PUT", f"/customers/{phone.anna}", anna)
    check((await phone.issue(fresh, 409))["error"] == "changed_elsewhere")
    fresh = await phone.do("GET", f"/documents/{made['id']}")
    await phone.profile(phone="0113 496 0999")
    check((await phone.issue(fresh, 409))["error"] == "changed_elsewhere")
    check((await phone.issue(await phone.do("GET", f"/documents/{made['id']}")))["number"] == "Q-0001")


async def test_issuing_twice_is_once(phone: App, pc: App) -> None:
    made = await phone.draft()
    body = {"approval": phone.approval("issue", made["id"], made["fingerprint"])}
    path = f"/documents/{made['id']}/issue"
    first, second = await asyncio.gather(phone.do("POST", path, body), phone.do("POST", path, body))
    check(first == second and first["number"] == "Q-0001", second)
    check((await pc.issue(made))["number"] == "Q-0001")  # another device, its own key, the same content
    check((await phone.issue(await phone.draft(about="Next")))["number"] == "Q-0002")


async def test_a_key_is_not_good_for_a_second_thing(phone: App) -> None:
    one, two, key = await phone.draft(), await phone.draft(about="Two"), str(uuid4())
    body = {"approval": phone.approval("issue", one["id"], one["fingerprint"], key)}
    await phone.do("POST", f"/documents/{one['id']}/issue", body)
    body = {"approval": phone.approval("issue", two["id"], two["fingerprint"], key)}
    check((await phone.do("POST", f"/documents/{two['id']}/issue", body, 409))["error"] == "key_reused")


async def test_many_at_once_get_numbers_without_a_gap(phone: App) -> None:
    drafts = [await phone.draft(about=f"Job {n}") for n in range(12)]
    done = await asyncio.gather(*(phone.issue(made) for made in drafts))
    check(sorted(d["number"] for d in done) == [f"Q-{n:04d}" for n in range(1, 13)], done)


async def test_an_issued_document_never_changes(phone: App, database: dict[str, str]) -> None:
    issued = await phone.issue(await phone.draft())
    body = {"version": issued["version"], "kind": "quote", "customer_id": phone.anna, "days": 1, "lines": []}
    check((await phone.do("PUT", f"/documents/{issued['id']}", body, 409))["error"] == "already_issued")
    check((await phone.do("POST", f"/documents/{issued['id']}/remove", None, 409))["error"] == "already_issued")
    anna = {"version": 1, "name": "Anna Cole-Smith", "address": "Elsewhere"}
    await phone.do("PUT", f"/customers/{phone.anna}", anna)
    await phone.do("POST", f"/customers/{phone.anna}/remove")
    seen = await phone.do("GET", f"/documents/{issued['id']}")
    check(seen["customer"] == issued["customer"] and seen["fingerprint"] == issued["fingerprint"])
    # Not even code with a mistake gets past Postgres.
    for change in (
        "UPDATE paperwork_document SET total = 1 WHERE id = %s",
        "UPDATE paperwork_document SET state = 'draft' WHERE id = %s",
        "UPDATE paperwork_document SET number = 'Q-0009' WHERE id = %s",
        "UPDATE paperwork_document SET state = 'paid' WHERE id = %s",
        "UPDATE paperwork_documentline SET price = 1 WHERE document_id = %s",
    ):
        with pytest.raises(psycopg.errors.RaiseException):
            as_owner(database, phone.shop, change, issued["id"])


async def test_the_apps_own_account_cannot_delete_or_renumber(phone: App, database: dict[str, str]) -> None:
    issued = await phone.issue(await phone.draft())
    with psycopg.connect(database["owner"]) as conn:
        tenant = conn.execute(
            "SELECT tenant_id FROM connector_user WHERE email = %s", (phone.shop.email,)
        ).fetchone()
    for change in (
        "DELETE FROM paperwork_document WHERE id = %(id)s",
        "DELETE FROM paperwork_documentline WHERE document_id = %(id)s",
        "UPDATE paperwork_numbercounter SET next = 1",
        "DELETE FROM paperwork_numbercounter",
        "DELETE FROM paperwork_removalrequest",
        "UPDATE paperwork_commandkey SET answer = '{}'",
    ):
        with psycopg.connect(database["app"]) as conn, pytest.raises(psycopg.Error):
            conn.execute("SELECT set_config('app.tenant', %s, true)", (str(tenant[0]),))  # type: ignore[index]
            conn.execute(change.encode(), {"id": issued["id"]})


# From quote to invoice to credit note


async def test_from_quote_to_invoice_to_credit_note(phone: App) -> None:
    quote = await phone.issue(await phone.draft())
    path = f"/documents/{quote['id']}"
    check((await phone.do("POST", path + "/invoice", {"id": str(uuid4())}, 409))["error"] == "quote_not_accepted")
    await phone.mark(quote, "accepted")
    price = {"version": 1, "name": "Kitchen tap", "unit": "each", "price": 9900, "tax_rate_id": phone.rate}
    await phone.do("PUT", f"/prices/{phone.tap}", price)
    new = {"id": str(uuid4())}
    invoice = await phone.do("POST", path + "/invoice", new)
    check(invoice["total"] == quote["total"] and invoice["lines"][0]["price"] == 8950, invoice)
    check(await phone.do("POST", path + "/invoice", new) == invoice)
    check((await phone.do("POST", path + "/invoice", {"id": str(uuid4())}, 409))["error"] == "has_an_invoice")
    invoice = await phone.issue(invoice)
    check(invoice["number"] == "INV-0001" and (await phone.do("GET", path))["state"] == "invoiced", invoice)
    await phone.mark(invoice, "paid")
    credit = {"id": str(uuid4()), "reason": "Tap was faulty"}
    path = f"/documents/{invoice['id']}"
    note = await phone.issue(await phone.do("POST", path + "/credit", credit))
    check(note["number"] == "CN-0001" and note["total"] == invoice["total"], note)
    check(note["corrects_number"] == "INV-0001" and note["due_on"] is None, note)
    check((await phone.do("GET", path))["state"] == "credited")
    again = {"id": str(uuid4()), "reason": "Twice"}
    check((await phone.do("POST", path + "/credit", again, 409))["error"] == "not_an_open_invoice")
    check((await phone.mark(invoice, "undo", 409))["error"] == "cannot_undo")
    await pdf_of(phone, note)


async def test_one_invoice_gets_one_credit_note(phone: App) -> None:
    invoice = await phone.issue(await phone.draft(kind="invoice"))
    path = f"/documents/{invoice['id']}/credit"
    await phone.do("POST", path, {"id": str(uuid4()), "reason": "Wrong"})
    again = await phone.do("POST", path, {"id": str(uuid4()), "reason": "Wrong again"}, 409)
    check(again["error"] == "has_a_credit_note", again)


async def test_marks_can_be_undone_and_repeated(phone: App) -> None:
    quote = await phone.issue(await phone.draft())
    body = {"key": str(uuid4()), "mark": "declined"}
    first = await phone.do("POST", f"/documents/{quote['id']}/mark", body)
    check(first == await phone.do("POST", f"/documents/{quote['id']}/mark", body) and first["state"] == "declined")
    check((await phone.mark(quote, "accepted", 409))["error"] == "wrong_state")
    check((await phone.mark(quote, "undo"))["state"] == "issued")
    check((await phone.mark(quote, "paid", 422))["error"] == "wrong_mark")


async def test_an_invoice_needs_an_address(phone: App) -> None:
    nobody = str(uuid4())
    await phone.do("PUT", f"/customers/{nobody}", {"version": 0, "name": "No Address"})
    check((await phone.draft(customer_id=nobody))["missing"] == [])
    check((await phone.draft(kind="invoice", customer_id=nobody))["missing"] == ["customer_without_address"])


async def test_tax_without_a_tax_number_is_refused(phone: App) -> None:
    await phone.profile(tax_number="")
    check((await phone.draft())["missing"] == ["tax_number_missing"])
    check((await phone.draft(lines=[phone.line(phone.tap, tax_rate_id=None)]))["missing"] == [])


# The business's own details


async def test_payment_details_need_an_approval_and_a_second_look(phone: App) -> None:
    now = await phone.do("GET", "/profile")
    skip = ("id", "version", "ai_on", "ai_agreed", "details_changed")
    body = {k: v for k, v in now.items() if k not in skip} | {"payment_words": "Pay to 99-99-99 99999999"}
    save: dict[str, Any] = {"version": now["version"], "profile": body}
    asked = await phone.do("PUT", "/profile", save, 428)
    check(asked["error"] == "approval_needed" and asked["fields"] == ["payment_words"], asked)
    save["approval"] = phone.approval("details", "profile", asked["fingerprint"]) | {"signature": ""}
    check((await phone.do("PUT", "/profile", save, 403))["error"] == "approval_not_valid")
    # An approval for other words does not fit these words.
    save["approval"] = phone.approval("details", "profile", "0" * 64)
    check((await phone.do("PUT", "/profile", save, 428))["error"] == "approval_needed")
    save["approval"] = phone.approval("details", "profile", asked["fingerprint"])
    check((await phone.do("PUT", "/profile", save))["details_changed"])
    made = await phone.draft()
    check(made["details_changed"] and (await phone.issue(made, 409))["error"] == "confirm_details")
    check((await phone.issue(made, details_confirmed=True))["number"] == "Q-0001")
    check(not (await phone.draft(about="Next"))["details_changed"])


async def test_an_old_approval_does_not_bring_old_details_back(phone: App) -> None:
    async def change(words: str) -> dict[str, Any]:
        now = await phone.do("GET", "/profile")
        skip = ("id", "version", "ai_on", "ai_agreed", "details_changed")
        body = {k: v for k, v in now.items() if k not in skip} | {"payment_words": words}
        save: dict[str, Any] = {"version": now["version"], "profile": body}
        asked = await phone.do("PUT", "/profile", save, 428)
        save["approval"] = phone.approval("details", "profile", asked["fingerprint"])
        await phone.do("PUT", "/profile", save)
        return save

    old = await change("The old bank")
    new = await change("The new bank")
    again = old | {"version": new["version"] + 1}
    check((await phone.do("PUT", "/profile", again, 428))["error"] == "approval_needed")
    check((await phone.do("GET", "/profile"))["payment_words"] == "The new bank")


async def test_details_and_issuing_at_once_never_wait_for_each_other(phone: App) -> None:
    drafts = [await phone.draft() for _ in range(6)]

    async def issue(document: dict[str, Any]) -> int:
        approval = phone.approval("issue", document["id"], document["fingerprint"])
        sent = await phone.send("POST", f"/documents/{document['id']}/issue", {"approval": approval})
        return sent.status_code

    async def save(number: int) -> int:
        now = await phone.do("GET", "/profile")
        skip = ("id", "version", "ai_on", "ai_agreed", "details_changed")
        body = {k: v for k, v in now.items() if k not in skip} | {"sign_off": f"Bye {number}"}
        return (await phone.send("PUT", "/profile", {"version": now["version"], "profile": body})).status_code

    codes = await asyncio.gather(*(issue(row) for row in drafts), *(save(n) for n in range(6)))
    check(set(codes) <= {200, 409} and codes[:6] == [200] * 6, codes)


async def test_the_page_shows_all_that_gets_fixed(phone: App) -> None:
    """Whatever the fingerprint covers must be readable before the owner says yes."""
    await phone.profile(trading_name="Hill & Son", legal_address="1 Law Street", email="hill@example.test")
    anna = {"version": 1, "name": "Anna Cole", "company": "Cole Cafe", "address": "9 High Street"}
    await phone.do("PUT", f"/customers/{phone.anna}", anna | {"phone": "0113 496 0002", "email": "a@example.test"})
    made = await phone.draft(kind="invoice", supply_on="2026-12-01", notes="Side door")
    page = (await phone.shop.web.get(f"/documents/{made['id']}")).text
    for text in (
        *("Hill Plumbing Ltd", "Hill &amp; Son", "1 Law Street", "hill@example.test", "GB123456789"),
        *("Anna Cole", "Cole Cafe", "9 High Street", "0113 496 0002", "a@example.test"),
        *("1 December 2026", "Side door", "00-00-00", "107.40"),
    ):
        check(text in page, text)


async def test_details_on_the_web_page(phone: App) -> None:
    web, row = phone.shop, await phone.do("GET", "/profile")
    names = ("legal_name", "trading_name", "address", "legal_address", "email", "phone", "tax_number", "currency")
    fields = {name: str(row[name]) for name in (*names, "payment_words", "terms")}
    fields |= {"version": str(row["version"]), "phone": "0113 496 0001"}
    done = await web.form("/business", page="/business", **fields)
    check(done.status_code == 302, done.text)
    fields |= {"version": str(row["version"] + 1), "payment_words": "New bank\n11-11-11"}
    page = await web.form("/business", page="/business", **fields)
    check("Change these details?" in page.text and "11-11-11" in page.text, page.text)
    exact = re.search(r'name="exact" value="([0-9a-f]{64})"', page.text)[1]  # type: ignore[index]
    done = await web.form("/business", page="/business", **fields, exact=exact)
    check(done.status_code == 302 and (await phone.do("GET", "/profile"))["payment_words"] == "New bank\n11-11-11")


# Messages and reminders


async def test_a_message_is_only_text(phone: App) -> None:
    issued = await phone.issue(await phone.draft())
    path, new = f"/documents/{issued['id']}/message", str(uuid4())
    message = await phone.do("POST", path, {"id": new, "purpose": "send_quote"})
    check(message["state"] == "ready" and "Q-0001" in message["text"] and "£107.40" in message["text"], message)
    shared = await phone.do("POST", f"/messages/{new}/shared")
    check(shared["state"] == "shared")


async def test_reminders_come_when_a_date_has_passed(phone: App, database: dict[str, str]) -> None:
    quote = await phone.issue(await phone.draft())
    invoice = await phone.issue(await phone.draft(kind="invoice", days=0))
    check((await phone.do("GET", "/reminders"))["reminders"] == [])
    # Time cannot be moved in an issued document, so the owner's wish is moved instead.
    await phone.profile(remind_quote_days=1, remind_invoice_days=1)
    from paperwork import reminders as module

    real = module.today_in
    try:
        from datetime import timedelta

        module.today_in = lambda zone: real(zone) + timedelta(days=3)
        found = (await phone.do("GET", "/reminders"))["reminders"]
    finally:
        module.today_in = real
    kinds = {(r["document_id"], r["kind"]) for r in found}
    check(kinds == {(quote["id"], "quote_unanswered"), (invoice["id"], "invoice_late")}, found)


# Sync


async def test_every_device_learns_of_every_change(phone: App, pc: App) -> None:
    first = await pc.do("GET", "/changes?after=0")
    kinds = [change["kind"] for change in first["changes"]]
    check(sorted(kinds) == ["customer", "price", "price", "profile", "tax_rate"], kinds)
    made = await phone.draft()
    await phone.do("POST", f"/customers/{phone.anna}/remove")
    later = await pc.do("GET", f"/changes?after={first['cursor']}")
    seen = {(change["kind"], change["id"], change["removed"]) for change in later["changes"]}
    check(seen == {("document", made["id"], False), ("customer", phone.anna, True)}, later)
    check((await pc.do("GET", f"/changes?after={later['cursor']}"))["changes"] == [])
    check((await pc.do("GET", "/changes?after=999999"))["reload"])
    check((await pc.do("GET", "/changes?after=1&generation=7"))["reload"])
    check((await pc.do("GET", "/changes?after=x", None, 422))["error"] == "bad_request")


async def test_a_page_never_passes_what_is_written_meanwhile(phone: App, monkeypatch: pytest.MonkeyPatch) -> None:
    """Records are read table by table. One that is saved in between waits for the next question."""
    from paperwork import records

    before = (await phone.do("GET", "/changes?after=0"))["cursor"]
    late = await phone.draft(about="Saved in between")
    real = records.sync_state

    def as_it_was(who: Any) -> Any:
        state = real(who)
        state.counter = before
        return state

    with monkeypatch.context() as patch:
        patch.setattr(records, "sync_state", as_it_was)
        page = await phone.do("GET", "/changes?after=0")
    check(page["cursor"] == before and late["id"] not in {c["id"] for c in page["changes"]}, page["cursor"])
    following = await phone.do("GET", f"/changes?after={before}")
    check(late["id"] in {c["id"] for c in following["changes"]}, following)


async def test_two_devices_bring_the_same_lost_draft_back(phone: App) -> None:
    first = await phone.draft()
    typed = phone.line(None, price_from="typed", price=first["lines"][0]["price"], tax_rate_id=phone.rate)
    typed |= {name: first["lines"][0][name] for name in ("name", "unit", "quantity")}
    second = await phone.draft(first["id"], lines=[typed])
    check(second["version"] == 1 and second["lines"][0]["id"] == first["lines"][0]["id"], second)
    body = {"version": 0, "kind": "quote", "customer_id": phone.anna, "about": "New tap", "days": 30}
    other = await phone.do("PUT", f"/documents/{first['id']}", body | {"lines": [typed | {"price": 1}]}, 409)
    check(other["error"] == "changed_elsewhere", other)


async def test_an_invoice_draft_sent_again_keeps_its_quote(phone: App) -> None:
    """After a restore a device may send a draft again that was made from a quote."""
    quote = await phone.issue(await phone.draft())
    draft = await phone.draft(kind="invoice", from_quote_id=quote["id"])
    check(draft["from_quote_id"] == quote["id"], draft)
    await phone.mark(quote, "accepted")  # the owner confirms the lost mark later
    second = await phone.do("POST", f"/documents/{quote['id']}/invoice", {"id": str(uuid4())}, 409)
    check(second["error"] == "has_an_invoice", second)
    body = {"version": 0, "kind": "invoice", "about": "", "days": 14, "lines": [], "from_quote_id": quote["id"]}
    check((await phone.do("PUT", f"/documents/{uuid4()}", body, 409))["error"] == "has_an_invoice")
    # The quote of this one is not here (yet). It counts as invoiced all the same.
    body["from_quote_id"] = str(uuid4())
    check((await phone.do("PUT", f"/documents/{uuid4()}", body))["from_quote_id"] is None)
    check((await phone.do("PUT", f"/documents/{uuid4()}", body, 409))["error"] == "has_an_invoice")


async def test_pages_of_changes_lose_nothing(phone: App, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(phone.shop.settings.__dict__, "changes_page", 3)
    for n in range(7):
        await phone.do("PUT", f"/customers/{uuid4()}", {"version": 0, "name": f"Person {n}"})
    found = await phone.changes()
    check(len(found) == 12 and len({change["id"] for change in found}) == 12, len(found))
    check([c["change"] for c in found] == sorted(c["change"] for c in found))


async def test_changes_made_at_once_are_never_skipped(phone: App, pc: App) -> None:
    """A reader that polls while others write must see every record, or a device would miss one for ever."""
    done = False

    async def write(n: int) -> None:
        for m in range(6):
            await phone.do("PUT", f"/customers/{uuid4()}", {"version": 0, "name": f"Person {n}-{m}"})

    async def read() -> set[str]:
        seen, after = set(), 0
        while True:
            last = done
            page = await pc.do("GET", f"/changes?after={after}")
            seen |= {c["customer"]["name"] for c in page["changes"] if c["kind"] == "customer" and c["customer"]}
            after = page["cursor"]
            if last and not page["more"]:
                return seen

    reader = asyncio.create_task(read())
    await asyncio.gather(*(write(n) for n in range(5)))
    done = True
    check(len(await reader) == 31, await reader)


# Separation


async def test_another_business_sees_and_touches_nothing(phone: App, make_business: Any) -> None:
    issued = await phone.issue(await phone.draft())
    await pdf_of(phone, issued)
    issued = await phone.do("GET", f"/documents/{issued['id']}")
    other = await (await App(await make_business(connected=False)).sign_in()).ready()
    check((await other.do("GET", f"/documents/{issued['id']}", None, 404))["error"] == "not_found")
    check((await other.do("GET", f"/files/{issued['pdf_id']}", None, 404))["error"] == "not_found")
    await other.mark(issued, "accepted", 404)
    taken = await other.do("PUT", f"/customers/{phone.anna}", {"version": 0, "name": "Mine now"}, 409)
    check(taken["error"] == "id_taken", taken)
    wrong = {"version": 0, "kind": "quote", "customer_id": phone.anna, "days": 1, "lines": []}
    check((await other.do("PUT", f"/documents/{uuid4()}", wrong, 422))["error"] == "unknown_customer")
    line = {"lines": [other.line(phone.tap)]}
    check((await other.do("PUT", f"/documents/{uuid4()}", wrong | line | {"customer_id": None}, 422))["error"])
    check((await other.do("POST", f"/devices/{phone.device_id}/remove"))["done"])
    check((await phone.send("GET", "/me")).status_code == 200)
    check((await other.shop.web.get(f"/documents/{issued['id']}")).status_code == 404)
    ids = {change["id"] for change in await other.changes()}
    check(not ids & {change["id"] for change in await phone.changes()})


# Requests from Claude, approved on the phone


async def test_a_request_from_claude_is_approved_on_the_phone(phone: App) -> None:
    await phone.profile(customer_source="hubspot")
    from conftest import soon
    from test_changes import booking

    asked = await booking(phone.shop, "Rahim", soon())
    waiting = (await phone.do("GET", "/requests"))["requests"][0]
    check(waiting["waiting"] and waiting["id"] == asked["action_id"], waiting)
    path = f"/requests/{waiting['id']}"
    wrong = {"approval": phone.approval("issue", waiting["id"], waiting["fingerprint"])}
    check((await phone.do("POST", path + "/approve", wrong, 403))["error"] == "approval_not_valid")
    check(phone.shop.bookings() == [])
    body = {"approval": phone.approval("request", waiting["id"], waiting["fingerprint"])}
    check((await phone.do("POST", path + "/approve", body))["state"] == "Done")
    check(len(phone.shop.bookings()) == 1)
    asked = await booking(phone.shop, "Karim", soon(4))
    waiting = (await phone.do("GET", "/requests"))["requests"][0]
    done = await phone.do("POST", f"/requests/{waiting['id']}/refuse", {"fingerprint": waiting["fingerprint"]})
    check(not done["waiting"] and len(phone.shop.bookings()) == 1, done)


# Sums


def test_the_rule_for_sums() -> None:
    from paperwork.totals import Item, work_out

    def item(quantity: str, price: int | None, percent: str | None) -> Item:
        return Item(Decimal(quantity), price, Decimal(percent) if percent else None)

    seen = work_out([item("0.5", 1, "20"), item("3", 333, "20"), item("1", 1000, None)], prices_include_tax=False)
    check((seen.line_net, seen.net, seen.tax, seen.total) == ([1, 999, 1000], 2000, 200, 2200), seen)
    seen = work_out([item("1", 100, "20"), item("1", 100, "20"), item("1", 100, "20")], prices_include_tax=True)
    check((seen.net, seen.tax, seen.total) == (250, 50, 300) and sum(n or 0 for n in seen.line_net) == 250, seen)
    check(not work_out([item("1", None, "20")], prices_include_tax=False).complete)


def test_every_table_with_business_content_has_row_security(database: dict[str, str], settings: Settings) -> None:
    """A new table must be put into one of the two lists on purpose."""
    outside = {
        *("connector_tenant", "connector_user", "connector_invite", "connector_claudeclient"),
        *("connector_clauderequest", "connector_grant", "connector_claudecode", "connector_claudetoken"),
        *("connector_connectstate",),
        *("api_apprequest", "api_device", "api_appcode", "api_apptoken", "api_recoverycode", "api_secondcontact"),
        *("intake_job", "intake_spendmonth", "intake_setaside", "intake_aiswitch"),
        *("django_migrations", "django_content_type", "django_session"),
        *("auth_group", "auth_group_permissions", "auth_permission"),
    }
    with psycopg.connect(database["owner"]) as conn:
        rows = conn.execute(
            "SELECT relname, relrowsecurity AND relforcerowsecurity FROM pg_class"
            " WHERE relkind = 'r' AND relnamespace = 'public'::regnamespace"
        ).fetchall()
    open_tables = {name for name, safe in rows if not safe}
    check(open_tables == outside, sorted(open_tables ^ outside))
    check(len(rows) - len(open_tables) >= 20, len(rows))
