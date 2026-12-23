"""Taking everything out, removing a business, a restored backup, a lost phone, and Claude with the own list."""

from __future__ import annotations

import csv
import functools
import io
import json
import zipfile
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode
from uuid import UUID, uuid4

import httpx
import psycopg
import pytest
from apps import ORIGIN, App, photo, voice
from checks import WRONG, check
from conftest import PASSWORD, Business, in_thread, soon
from django.core.management import CommandError, call_command
from django.db import connections
from test_apps import shop_prove
from test_rules import tenant

from paperwork import export
from paperwork.leaving import RemovalLog, everything_of


@pytest.fixture
async def phone(shop: Business) -> App:
    return await (await App(shop).sign_in()).ready()


def as_table_owner(work: Any, *values: Any, **more: Any) -> Any:
    """Run a command the way the server scripts do: with the account that owns the tables. Only this thread's own
    connection changes; the app goes on with its own account at the same time."""
    connection = connections["default"]
    connection.close()
    usual = connection.settings_dict
    options = {name: value for name, value in usual.get("OPTIONS", {}).items() if name != "pool"}
    connection.settings_dict = {**usual, "USER": "connector_owner", "OPTIONS": options}
    try:
        return work(*values, **more)
    finally:
        connection.close()
        connection.settings_dict = usual


async def command(name: str, *values: Any) -> str:
    out = io.StringIO()
    await in_thread(as_table_owner, call_command, name, *values, stdout=out)
    return out.getvalue()


# Export


async def test_everything_can_be_taken_out(phone: App) -> None:
    issued = await phone.issue(await phone.draft(about="=1+1"))
    await phone.upload(photo(), "image/jpeg", picture := str(uuid4()))
    note = {"text": "a note", "recorded_at": datetime.now(UTC).isoformat(), "photo_ids": [picture]}
    await phone.do("PUT", f"/captures/{uuid4()}", note)
    await phone.shop.parts.jobs.idle()
    for answer in (await phone.send("GET", "/export"), await phone.shop.form("/account/export", page="/account")):
        check(answer.status_code == 200 and answer.headers["content-type"] == "application/zip", answer.text)
        with zipfile.ZipFile(io.BytesIO(answer.content)) as made:
            names = set(made.namelist())
            check(made.read("pdf/Q-0001.pdf").startswith(b"%PDF-") and f"photos/{picture}.jpg" in names, names)
            rows = list(csv.DictReader(io.StringIO(made.read("documents.csv").decode("utf-8-sig"))))
            check([(r["number"], r["total"], r["about"]) for r in rows] == [("Q-0001", "107.40", "'=1+1")], rows)
            check(b"Anna Cole" in made.read("customers.csv") and b"89.50" in made.read("prices.csv"))
            check(b"a note" in made.read("notes.csv") and issued["number"].encode() in made.read("activity.csv"))
    check((await phone.send("GET", "/export")).status_code == 200)
    check((await phone.send("GET", "/export")).status_code == 429)


def tables_of(content: bytes) -> dict[str, list[dict[str, str]]]:
    with zipfile.ZipFile(io.BytesIO(content)) as made:
        return {
            name: list(csv.DictReader(io.StringIO(made.read(name).decode("utf-8-sig"))))
            for name in made.namelist()
            if name.endswith(".csv")
        }


async def test_the_download_holds_what_the_privacy_page_names(phone: App, make_business: Any) -> None:
    shop, other = phone.shop, await (await App(await make_business(connected=False)).sign_in()).ready()
    issued = await phone.issue(await phone.draft(notes="Ring the bell", about="New tap"))
    waiting = await phone.draft(about="Later job")
    await phone.do("POST", f"/documents/{issued['id']}/message", {"id": str(uuid4()), "purpose": "send_quote"})
    await other.issue(await other.draft(about="Of somebody else"))
    _, asked = await shop.ask(
        "request_new_customer", first_name="Nadia", email="nadia@example.test", phone="0123 456"
    )
    await shop.decide(asked, "refuse")
    await shop.ask("find_customers", words="Leaking roof")
    await shop_prove(shop, "/account/contact", contact="0113 496 0123")
    await shop_prove(shop, "/account/codes")
    content = (await phone.send("GET", "/export")).content
    found = tables_of(content)
    documents = {row["about"]: row for row in found["documents.csv"]}
    check(
        set(documents) == {"New tap", "Later job"} and documents["New tap"]["notes"] == "Ring the bell", documents
    )
    check(documents["Later job"]["customer"] == "Anna Cole" and not documents["Later job"]["number"], documents)
    check(documents["Later job"]["id"] == waiting["id"])
    check([(m["number"], m["purpose"]) for m in found["messages.csv"]] == [("Q-0001", "send_quote")], found)
    check("Q-0001" in found["messages.csv"][0]["text"], found["messages.csv"])
    (request,) = found["requests.csv"]
    check("nadia@example.test" in request["details"] and "0123 456" in request["details"], request)
    check(request["state"] == "Refused by the owner" and request["decided"] and request["asked by"], request)
    check(any("Leaking roof" in row["details"] for row in found["activity.csv"]), found["activity.csv"])
    account = {row["what"]: row["value"] for row in found["account.csv"]}
    check(account["email"] == shop.email and account["second contact since"] and account["last sign-in"], account)
    check(int(account["recovery codes left"]) > 0, account)
    check(account["booking calendar"], account)
    check(found["lines.csv"][0]["position"] == "1", found["lines.csv"])
    check([row["app"] for row in found["devices.csv"]] == ["android"], found["devices.csv"])
    check(
        {row["tool"] for row in found["connections.csv"]} == {"hubspot", "google", "stripe"},
        found["connections.csv"],
    )
    check(len(found["claude.csv"]) == 1 and found["claude.csv"][0]["may"], found["claude.csv"])
    business = {row["what"]: row["value"] for row in found["business.csv"]}
    check(business["quote valid days"] == "30" and business["written"], business)
    check({"kind": "quote", "prefix": "Q-", "next": "2"} in found["numbers.csv"], found["numbers.csv"])
    # Nothing of another business, and nothing that would open the account.
    whole = json.dumps(found) + zipfile.ZipFile(io.BytesIO(content)).read("README.txt").decode()
    secrets = [
        other.shop.email,
        "Of somebody else",
        "496 0123",
        PASSWORD,
        "argon2",
        shop.token,
        shop.refresh,
        shop.secret,
    ]
    secrets += [phone.access, phone.refresh, phone.thumbprint()]
    check(not [word for word in secrets if word in whole])


OPENS_THE_ACCOUNT = "would let a finder of the file in"
INSIDE = "how the service works inside; the README names what is personal"
REMOVED = "removed records are left out, so it is always empty"
OWNER = "there is one owner, and the file is theirs"
SYNCED = {"version": INSIDE, "change": INSIDE, "removed_at": REMOVED}
LEFT_OUT: dict[str, dict[str, str]] = {
    "Tenant": {"id": INSIDE},
    "User": {"password": OPENS_THE_ACCOUNT, "totp_sealed": OPENS_THE_ACCOUNT, "id": OWNER}
    | dict.fromkeys(("totp_last_step", "failed_logins", "locked_until", "session_epoch"), INSIDE),
    "Grant": {"id": INSIDE, "client_id": INSIDE, "user_id": OWNER},
    "Connection": {"id": INSIDE, "sealed": OPENS_THE_ACCOUNT},
    "BookingCalendar": {},
    "Action": {"payload_hash": INSIDE, "decided_by_id": OWNER, "requested_by_id": "its name is there"},
    "Activity": {"id": INSIDE},
    "Device": {"key_thumbprint": OPENS_THE_ACCOUNT, "approval_key": OPENS_THE_ACCOUNT, "user_id": OWNER},
    "Profile": SYNCED | {"id": INSIDE, "details_changed": INSIDE},
    "Customer": SYNCED,
    "TaxRate": SYNCED,
    "PriceItem": SYNCED,
    "Document": SYNCED
    | dict.fromkeys(("lost_quote_id", "sequence", "fingerprint", "paper_version"), INSIDE)
    | {"issued_by_id": OWNER},
    "DocumentLine": {"id": INSIDE, "item_id": INSIDE, "tax_rate_id": "its name and percent are there"},
    "NumberCounter": {"id": INSIDE, "confirmed": INSIDE},
    "Message": SYNCED,
    "File": {"stored_as": INSIDE, "key_sealed": OPENS_THE_ACCOUNT},
    "Capture": SYNCED,
    "RestoreCheck": {},
    "AiUse": {"id": INSIDE, "microdollars": "what it cost the service; the README names it"},
}
WHOLE_TABLES_LEFT_OUT = {
    **dict.fromkeys(
        ("ClaudeToken", "ClaudeCode", "ClaudeClient", "Invite", "AppToken", "AppCode"), OPENS_THE_ACCOUNT
    ),
    "AppRequest": OPENS_THE_ACCOUNT,
    "RecoveryCode": "how many are left is in account.csv",
    "SecondContact": "since when is in account.csv; what it is would help a finder of the file",
    "CommandKey": "answers kept for a repeated request; the README names them",
    **dict.fromkeys(("PurgedId", "SyncState", "Job"), INSIDE),
    "RemovalRequest": "asking and cancelling are in the activity list",
}


async def test_every_stored_column_is_in_the_download_or_left_out_on_purpose(phone: App) -> None:
    """A new column that nobody thought of is found here. See the list of what is kept on the privacy page."""
    models = {rows.model.__name__: rows.model for rows in await in_thread(everything_of, uuid4())}
    known = set(LEFT_OUT) | set(WHOLE_TABLES_LEFT_OUT)
    check(set(models) == known, set(models) ^ known)
    check({model.__name__ for model in export.SHEETS} == set(LEFT_OUT), "a sheet that nobody lists")
    wrong = {}
    for model, columns in export.SHEETS.items():
        stored = {field.attname for field in model._meta.concrete_fields} - {"tenant_id"}
        shown = {source.removeprefix("get_").removesuffix("_display") for source in columns.values()}
        left_out = set(LEFT_OUT[model.__name__])
        if stored != shown | left_out or shown & left_out:
            wrong[model.__name__] = (stored ^ (shown | left_out)) | (shown & left_out)
    check(not wrong, wrong)
    # And every sheet is really written, each into its own file.
    heads = {}
    with zipfile.ZipFile(io.BytesIO((await phone.send("GET", "/export")).content)) as made:
        for name in [name for name in made.namelist() if name.endswith(".csv")]:
            rows = list(csv.reader(io.StringIO(made.read(name).decode("utf-8-sig"))))
            heads[name] = {row[0] for row in rows} if rows[0] == ["what", "value"] else set(rows[0])
    upright = {"Tenant": "account.csv", "User": "account.csv", "Profile": "business.csv"}
    for model, columns in export.SHEETS.items():
        if model.__name__ == "BookingCalendar":
            continue  # only there when a calendar is chosen; the test above looks at it
        fits = {name for name, words in heads.items() if set(columns) <= words}
        check(len(fits) == 1, model, fits)
        check(upright.get(model.__name__) in (None, *fits), model, fits)


async def test_the_download_says_what_is_missing(phone: App) -> None:
    """A PDF that is not made yet, and that words of removed records can still stand somewhere else."""
    issued = await phone.issue(await phone.draft(about="No PDF yet"))
    await phone.shop.parts.jobs.idle()
    await in_thread(forget_the_pdf, phone.shop, issued["id"])
    removed = await phone.draft(about="Thrown away")
    await phone.do("POST", f"/documents/{removed['id']}/remove")
    content = (await phone.send("GET", "/export")).content
    with zipfile.ZipFile(io.BytesIO(content)) as made:
        check(f"pdf/{issued['number']}.missing.txt" in made.namelist(), made.namelist())
        readme = " ".join(made.read("README.txt").decode().split())
    check("Their words can still stand in documents you issued" in readme, readme)
    check([row["about"] for row in tables_of(content)["documents.csv"]] == ["No PDF yet"])


async def test_a_lost_file_leaves_no_empty_one_in_the_download(phone: App) -> None:
    await phone.upload(photo(), "image/jpeg", picture := str(uuid4()))
    note = {"text": "a note", "recorded_at": datetime.now(UTC).isoformat(), "photo_ids": [picture]}
    await phone.do("PUT", f"/captures/{uuid4()}", note)
    folder = phone.shop.settings.files_dir
    lost = [path for path in folder.rglob("*") if path.is_file()]
    check(lost)
    for path in lost:
        path.unlink()
    with zipfile.ZipFile(io.BytesIO((await phone.send("GET", "/export")).content)) as made:
        names = [name for name in made.namelist() if "/" in name]
    check(names == [f"photos/{picture}.jpg.missing.txt"], names)


def forget_the_pdf(shop: Business, document_id: str) -> None:
    from connector.data import business
    from connector.models import User
    from paperwork.models import Document

    tenant = User.objects.get(email=shop.email).tenant_id
    with business(tenant):
        Document.objects.filter(pk=document_id).update(pdf_id=None)


# Removing the business


async def test_removing_a_business_from_request_to_the_last_row(
    phone: App, make_business: Any, database: dict[str, str]
) -> None:
    shop, other = phone.shop, await (await App(await make_business(connected=False)).sign_in()).ready()
    await phone.upload(voice(), "audio/mp4")
    issued = await phone.issue(await phone.draft())
    kept = await other.issue(await other.draft())
    await shop.parts.jobs.idle()
    who = await tenant(shop)
    page = "/account/remove"
    check("Sign in to remove it" in (await phone.browser.get(page)).text)  # public, for the app stores
    answer = await shop.form(page, page=page, choice="remove", password=WRONG, code="000000")
    check(answer.status_code == 401 and (await phone.send("GET", "/me")).status_code == 200)
    asked = await shop_prove(shop, page, page=page, choice="remove")
    check("Everything is deleted on" in asked.text, asked.text)
    # All access ends at once.
    check((await phone.send("GET", "/me")).status_code == 401 and (await phone.renew()).status_code == 400)
    check((await shop.rpc("tools/list")).status_code == 401)
    check((await shop.web.get("/home")).status_code == 302)
    # During the wait only the export and changing one's mind are open.
    await shop.sign_in()
    for path in ("/home", "/connections", "/business", "/account", f"/documents/{issued['id']}"):
        check((await shop.web.get(path)).headers.get("location") == page, path)
    check(await App(shop).get_code() == "access_denied")
    check((await shop.form("/account/export", page=page)).content.startswith(b"PK"))
    await shop.form(page, page=page, choice="cancel")
    check((await shop.web.get("/home")).status_code == 200)
    # Asked again, and the time is over.
    await shop_prove(shop, page, page=page, choice="remove")
    await shop.parts.jobs.idle()
    check(await command("remove_due") == "")
    with psycopg.connect(database["owner"]) as conn:
        conn.execute("SELECT set_config('app.tenant', %s, true)", (str(who),))
        conn.execute(
            "UPDATE paperwork_removalrequest SET due_at = now() - interval '1 hour' WHERE cancelled_at IS NULL"
        )
    names = {path.name for path in shop.settings.files_dir.glob("??/*")}
    said = await command("remove_due")
    check(said == f"removed {who}\n", said)
    left = {path.name for path in shop.settings.files_dir.glob("??/*")}
    check(len(names) - len(left) == 2, names, left)
    check(rows_about(database, who) == {}, rows_about(database, who))
    check((await other.do("GET", f"/documents/{kept['id']}"))["number"] == "Q-0001")
    kinds = [line["kind"] for line in RemovalLog(shop.settings.files_dir).lines() if line["tenant"] == str(who)]
    check(kinds == ["removal_asked", "removal_cancelled", "removal_asked", "business"], kinds)


def rows_about(database: dict[str, str], who: UUID) -> dict[str, int]:
    """Looks at the tables that really exist, so a new table that was forgotten is found."""
    found = {}
    with psycopg.connect(database["admin"].rsplit("/", 1)[0] + "/" + database["name"]) as conn:
        tables = conn.execute(
            "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'public'"
            " AND (column_name = 'tenant_id' OR (table_name = 'connector_tenant' AND column_name = 'id'))"
        ).fetchall()
        check(len(tables) >= 25, tables)
        for table, column in tables:
            question = psycopg.sql.SQL("SELECT count(*) FROM {} WHERE {} = %s")
            names = psycopg.sql.Identifier(table), psycopg.sql.Identifier(column)
            count = conn.execute(question.format(*names), (who,)).fetchone()
            if count and count[0]:
                found[table] = count[0]
    return found


async def test_the_apps_own_account_cannot_remove_a_business(phone: App) -> None:
    await phone.issue(await phone.draft())
    with pytest.raises(CommandError, match="table owner"):
        await in_thread(call_command, "remove_business", "--email", phone.shop.email, "--confirm")
    counted = await command("remove_business", "--email", phone.shop.email)
    check("Document: 1" in counted and "Nothing was removed" in counted, counted)
    check((await phone.do("GET", "/me"))["email"] == phone.shop.email)


async def test_a_first_load_ends_also_after_a_purge(phone: App, monkeypatch: pytest.MonkeyPatch) -> None:
    """A purge raises the oldest cursor that is still good. A device in its first load must not start again."""
    from paperwork.leaving import purge

    monkeypatch.setitem(phone.shop.settings.__dict__, "changes_page", 3)
    for number in range(8):
        await phone.do("PUT", f"/customers/{uuid4()}", {"version": 0, "name": f"Person {number}"})
    old = (await phone.do("GET", "/changes?after=0"))["cursor"]
    check(old < 0)  # a first load is under way
    for _ in range(3):
        gone = await phone.draft()
        await phone.do("POST", f"/documents/{gone['id']}/remove")
    settings = phone.shop.settings.model_copy(update={"purge_removed_days": -1})
    await in_thread(purge, await tenant(phone.shop), settings)
    after, names = 0, []
    for _ in range(20):
        page = await phone.do("GET", f"/changes?after={after}")
        check(not page["reload"], after, page)
        names += [row["customer"]["name"] for row in page["changes"] if row["kind"] == "customer"]
        after = page["cursor"]
        if not page["more"]:
            break
    check(sorted(names) == ["Anna Cole", *(f"Person {n}" for n in range(8))] and after > 0, names)
    # A device that had everything and then stood still for too long does start again.
    check((await phone.do("GET", f"/changes?after={-old}"))["reload"])


async def test_old_removal_marks_are_purged_and_cannot_come_back(phone: App) -> None:
    from paperwork.leaving import purge

    path = f"/customers/{phone.anna}"
    before = (await phone.do("GET", "/changes?after=0"))["cursor"]
    draft = await phone.draft()
    await phone.do("POST", f"/documents/{draft['id']}/remove")
    await phone.do("POST", path + "/remove")
    who, soon_ = await tenant(phone.shop), phone.shop.settings.model_copy(update={"purge_removed_days": -1})
    await in_thread(purge, who, soon_)
    check((await phone.do("GET", f"/changes?after={before}"))["reload"])
    check(phone.anna not in str(await phone.changes()))
    body = {"version": 0, "name": "Anna again"}
    check((await phone.do("PUT", path, body, 410))["error"] == "removed_elsewhere")


# A restored backup


async def test_a_restored_backup_never_doubles_and_never_hides_a_loss(
    phone: App, database: dict[str, str]
) -> None:
    """Every business is touched by the restore step, so this test checks the state and then puts AI on again."""
    shop = phone.shop
    first = await phone.issue(await phone.draft())
    await phone.draft(removed := str(uuid4()))
    await shop.parts.jobs.idle()
    backup_counter = (await phone.do("GET", "/changes?after=0"))["cursor"]
    # After the backup: one more document, a mark, a removal. The device still knows them.
    lost = await phone.issue(await phone.draft(about="Lost by the server"))
    await phone.mark(first, "accepted")
    await phone.do("POST", f"/documents/{removed}/remove")
    await shop.parts.jobs.idle()
    who = await tenant(shop)
    go_back(database, who, [lost["id"]], first["id"], removed, backup_counter)
    await command("after_restore")
    try:
        await after_the_restore(phone, first, lost, removed, backup_counter)
    finally:
        await in_thread(call_command, "ai", "on")


def go_back(database: dict[str, str], who: UUID, lost: list[str], first: str, removed: str, counter: int) -> None:
    """What this business's rows looked like when the backup was made."""
    with psycopg.connect(database["admin"].rsplit("/", 1)[0] + "/" + database["name"]) as conn:
        conn.execute("SET session_replication_role = replica")  # no triggers
        conn.execute("DELETE FROM paperwork_documentline WHERE document_id = ANY(%s::uuid[])", (lost,))
        conn.execute("DELETE FROM paperwork_document WHERE id = ANY(%s::uuid[])", (lost,))
        conn.execute("UPDATE paperwork_document SET state = 'issued' WHERE id = %s", (first,))
        conn.execute("UPDATE paperwork_document SET removed_at = NULL WHERE id = %s", (removed,))
        conn.execute("UPDATE paperwork_numbercounter SET next = 2 WHERE tenant_id = %s AND kind = 'quote'", (who,))
        conn.execute("UPDATE paperwork_syncstate SET counter = %s WHERE tenant_id = %s", (counter, who))
        conn.execute("DELETE FROM paperwork_commandkey WHERE tenant_id = %s", (who,))


async def after_the_restore(
    phone: App, first: dict[str, Any], lost: dict[str, Any], removed: str, backup_counter: int
) -> None:
    page = await phone.do("GET", "/changes?after=0&generation=1")
    check(page["reload"] and page["generation"] > 1 and page["restored_counter"] == backup_counter, page)
    # Removed after the backup stays removed.
    check((await phone.send("GET", f"/documents/{removed}")).status_code == 404)
    # Nothing is issued before the numbers are confirmed.
    made = await phone.draft(about="New work")
    check(made["missing"] == ["numbers_not_confirmed"], made)
    check((await phone.do("GET", "/reminders"))["marks_may_be_missing"])
    numbers = {"quote": 1, "invoice": 0, "credit_note": 0}
    check((await phone.do("POST", "/restore/numbers", numbers | {"quote": 0}, 422))["error"] == "number_too_low")
    check(
        (await phone.do("POST", "/restore/numbers", numbers | {"quote": 999}, 422))["error"] == "number_too_high"
    )
    state = await phone.do("POST", "/restore/numbers", numbers | {"quote": 2})
    quotes = next(row for row in state["numbers"] if row["kind"] == "quote")
    check(quotes["next"] == 3 and quotes["missing"] == ["Q-0002"], quotes)
    # What the device still holds waits for the owner's yes.
    held = claimed(lost)
    await phone.do("POST", "/restore/marks", {"document_id": first["id"], "mark": "accepted"})
    await phone.do("POST", "/restore/documents", held)
    state = await phone.do("POST", "/restore/documents", held)
    check(len(state["checks"]) == 2, state)
    check((await phone.do("GET", f"/documents/{first['id']}"))["state"] == "issued")
    forged = held | {"id": str(uuid4()), "sums": [1, 1, 2]}
    state = await phone.do("POST", "/restore/documents", forged)
    ids = {row["number"] + row["kind"]: row["id"] for row in state["checks"][:2]}
    bad = next(row["id"] for row in state["checks"] if row["id"] not in ids.values())
    check((await take_back(phone, state, bad, 422))["error"] == "sums_differ")
    await phone.do("POST", f"/restore/checks/{ids['Q-0001mark']}", {"apply": True})
    state = await take_back(phone, state, ids["Q-0002document"])
    back = await phone.do("GET", f"/documents/{lost['id']}")
    check(back["number"] == "Q-0002" and back["recovered"] and back["total"] == lost["total"], back)
    check(back["issued_on"] == lost["issued_on"] and back["customer"] == lost["customer"], back)
    check((await phone.do("GET", f"/documents/{first['id']}"))["state"] == "accepted")
    check(next(row for row in state["numbers"] if row["kind"] == "quote")["missing"] == [], state)
    check((await phone.issue(await phone.do("GET", f"/documents/{made['id']}")))["number"] == "Q-0003")
    check(not (await phone.do("POST", "/restore/close"))["checks_open"])
    check(not (await phone.do("GET", "/reminders"))["marks_may_be_missing"])


async def take_back(phone: App, state: dict[str, Any], check_id: str, status: int = 200) -> dict[str, Any]:
    """The owner saw the whole document and signs exactly that one."""
    row = next(row for row in state["checks"] if row["id"] == check_id)
    body = {"apply": True, "approval": phone.approval("restore", check_id, row["fingerprint"])}
    return dict(await phone.do("POST", f"/restore/checks/{check_id}", body, status))


async def restored(shop: Business, database: dict[str, str]) -> tuple[App, dict[str, Any]]:
    """An owner whose second quote was lost by a restore, and that quote as the device still holds it."""
    phone = await (await App(shop).sign_in()).ready()
    first = await phone.issue(await phone.draft())
    await shop.parts.jobs.idle()
    counter = (await phone.do("GET", "/changes?after=0"))["cursor"]
    lost = await phone.issue(await phone.draft(about="Lost by the server"))
    await shop.parts.jobs.idle()
    go_back(database, await tenant(shop), [lost["id"]], first["id"], str(uuid4()), counter)
    await command("after_restore")
    await in_thread(call_command, "ai", "on")
    return phone, claimed(lost)


async def test_taking_a_document_back_needs_the_owners_yes(shop: Business, database: dict[str, str]) -> None:
    """Otherwise a stolen token could turn its own words into an issued invoice."""
    phone, held = await restored(shop, database)
    await phone.do("POST", "/restore/numbers", {"quote": 2, "invoice": 0, "credit_note": 0})
    await phone.do("POST", "/restore/close")
    forged = held | {"business": held["business"] | {"payment_words": "Pay to 99-99-99"}}
    state = await phone.do("POST", "/restore/documents", forged)
    check(state["checks_open"], state)  # something was found after all, so the owner is warned again
    row = state["checks"][0]
    path = f"/restore/checks/{row['id']}"
    check(row["document"]["business"]["payment_words"] == "Pay to 99-99-99", row)  # all of it can be shown
    check((await phone.do("POST", path, {"apply": True}, 428))["error"] == "approval_needed")
    for wrong in (
        phone.approval("restore", row["id"], row["fingerprint"]) | {"signature": ""},
        phone.approval("issue", row["id"], row["fingerprint"]),
        phone.approval("restore", str(uuid4()), row["fingerprint"]),
    ):
        answer = await phone.do("POST", path, {"apply": True, "approval": wrong}, 403)
        check(answer["error"] == "approval_not_valid", answer)
    other = {"apply": True, "approval": phone.approval("restore", row["id"], "0" * 64)}
    check((await phone.do("POST", path, other, 409))["error"] == "changed_elsewhere")
    pc = await App(shop, "windows", approves=False).sign_in()
    answer = await pc.do("POST", path, {"apply": True}, 403)
    check(answer["error"] == "use_web_page" and answer["page"].endswith(f"/restored/{row['id']}"), answer)
    check((await phone.send("GET", f"/documents/{held['id']}")).status_code == 404)
    # On the web page the owner sees every word, and "I do not know this" ends it.
    page = await shop.web.get(f"/restored/{row['id']}")
    check("Pay to 99-99-99" in page.text and "GB123456789" in page.text and "107.40" in page.text, page.text)
    done = await shop.form(f"/restored/{row['id']}", page=f"/restored/{row['id']}", choice="no", exact="")
    check(done.status_code == 302, done.text)
    check((await phone.send("GET", f"/documents/{held['id']}")).status_code == 404)


async def test_a_document_is_taken_back_on_the_web_page(shop: Business, database: dict[str, str]) -> None:
    phone, held = await restored(shop, database)
    state = await phone.do("POST", "/restore/documents", held)
    row = state["checks"][0]
    path = f"/restored/{row['id']}"
    check((await take_back(phone, state, row["id"], 409))["error"] == "numbers_not_confirmed")
    await phone.do("POST", "/restore/numbers", {"quote": 2, "invoice": 0, "credit_note": 0})
    check((await shop.form(path, page=path, choice="take", exact="0" * 64)).status_code == 409)
    done = await shop.form(path, page=path, choice="take", exact=row["fingerprint"])
    check(done.headers["location"] == f"/documents/{held['id']}", done.text)
    back = await phone.do("GET", f"/documents/{held['id']}")
    check(back["number"] == "Q-0002" and back["recovered"], back)
    check((await shop.web.get(path)).status_code == 404)


async def test_an_issued_document_takes_the_place_of_its_older_draft(
    shop: Business, database: dict[str, str]
) -> None:
    """The backup was made between writing the invoice and issuing it."""
    phone = await (await App(shop).sign_in()).ready()
    quote = await phone.issue(await phone.draft())
    await phone.mark(quote, "accepted")
    draft = await phone.do("POST", f"/documents/{quote['id']}/invoice", {"id": str(uuid4())})
    await shop.parts.jobs.idle()
    counter = (await phone.do("GET", "/changes?after=0"))["cursor"]
    issued = await phone.issue(draft)
    await shop.parts.jobs.idle()
    who = await tenant(shop)
    with psycopg.connect(database["admin"].rsplit("/", 1)[0] + "/" + database["name"]) as conn:
        conn.execute("SET session_replication_role = replica")
        conn.execute(
            "UPDATE paperwork_document SET state = 'draft', number = NULL, sequence = NULL, issued_at = NULL,"
            " issued_by_id = NULL, issued_on = NULL, due_on = NULL, customer_copy = NULL, business_copy = NULL,"
            " fingerprint = '', pdf_id = NULL, about = 'An older word', heard = %s WHERE id = %s",
            ('{"text": "Words of the voice note", "customer": "", "lines": [], "doubts": []}', issued["id"]),
        )
        conn.execute("UPDATE paperwork_document SET state = 'accepted' WHERE id = %s", (quote["id"],))
        conn.execute(
            "UPDATE paperwork_numbercounter SET next = 1 WHERE tenant_id = %s AND kind = 'invoice'", (who,)
        )
        conn.execute("UPDATE paperwork_syncstate SET counter = %s WHERE tenant_id = %s", (counter, who))
        conn.execute("DELETE FROM paperwork_commandkey WHERE tenant_id = %s", (who,))
    await command("after_restore")
    await in_thread(call_command, "ai", "on")
    state = await phone.do("POST", "/restore/documents", claimed(issued))
    await phone.do("POST", "/restore/numbers", {"quote": 1, "invoice": 1, "credit_note": 0})
    # The customer has INV-0001. Issuing the old draft now would give the same paper a second number.
    old = await phone.do("GET", f"/documents/{issued['id']}")
    check(old["missing"] == ["restore_check_open"], old)
    check((await phone.issue(old, status=422))["error"] == "not_ready")
    await take_back(phone, state, state["checks"][0]["id"])
    back = await phone.do("GET", f"/documents/{issued['id']}")
    check(back["heard"] is None, back)  # an issued paper can never be changed, so the words would stay for ever
    check(back["number"] == "INV-0001" and back["about"] == issued["about"] and back["recovered"], back)
    check(back["from_quote_id"] == quote["id"] and len(back["lines"]) == len(issued["lines"]), back)
    check((await phone.do("GET", f"/documents/{quote['id']}"))["state"] == "invoiced")
    again = await phone.do("POST", "/restore/documents", claimed(issued), 409)
    check(again["error"] == "already_there", again)


async def test_a_number_that_a_device_still_holds_is_not_given_again(
    shop: Business, database: dict[str, str]
) -> None:
    phone, held = await restored(shop, database)
    low = {"quote": 1, "invoice": 0, "credit_note": 0}
    # The device comes first: the owner cannot confirm a lower number.
    await phone.do("POST", "/restore/documents", held)
    check((await phone.do("POST", "/restore/numbers", low, 422))["error"] == "number_too_low")
    await phone.do("POST", "/restore/numbers", low | {"quote": 2})
    # Another device comes after the owner's answer, with a higher number: the owner is asked again.
    later = held | {"id": str(uuid4()), "number": "Q-0004"}
    await phone.do("POST", "/restore/documents", later)
    check((await phone.draft())["missing"] == ["numbers_not_confirmed"])
    await phone.do("POST", "/restore/numbers", low | {"quote": 4})
    check((await phone.issue(await phone.draft()))["number"] == "Q-0005")
    for wrong, code in (("Q-9999999", "number_too_high"), ("X-1", "wrong_number"), ("Q-3", "wrong_number")):
        body = held | {"id": str(uuid4()), "number": wrong}
        check((await phone.do("POST", "/restore/documents", body, 422))["error"] == code, wrong)


def claimed(document: dict[str, Any]) -> dict[str, Any]:
    """What a device sends of its own copy."""
    same = ("id", "kind", "number", "issued_on", "due_on", "supply_on", "about", "notes", "days", "reason")
    line = ("name", "unit", "quantity", "price", "tax_name", "tax_percent")
    return {
        **{name: document[name] for name in (*same, "currency", "prices_include_tax", "customer", "business")},
        "corrects": document["corrects_number"],
        "from_quote_id": document["from_quote_id"],
        "lines": [{name: row[name] for name in line} for row in document["lines"]],
        "sums": [document["net"], document["tax"], document["total"]],
    }


def forget(
    database: dict[str, str], who: UUID, lost: list[str], counter: int, nexts: dict[str, int], **states: str
) -> None:
    """The backup knows nothing of these documents, and `states` are the ones the others had then."""
    with psycopg.connect(database["admin"].rsplit("/", 1)[0] + "/" + database["name"]) as conn:
        conn.execute("SET session_replication_role = replica")
        conn.execute("DELETE FROM paperwork_documentline WHERE document_id = ANY(%s::uuid[])", (lost,))
        conn.execute("DELETE FROM paperwork_document WHERE id = ANY(%s::uuid[])", (lost,))
        for state, record in states.items():
            conn.execute("UPDATE paperwork_document SET state = %s WHERE id = %s", (state, record))
        for kind, following in nexts.items():
            conn.execute(
                "UPDATE paperwork_numbercounter SET next = %s WHERE tenant_id = %s AND kind = %s",
                (following, who, kind),
            )
        conn.execute("UPDATE paperwork_syncstate SET counter = %s WHERE tenant_id = %s", (counter, who))
        conn.execute("DELETE FROM paperwork_commandkey WHERE tenant_id = %s", (who,))


async def test_a_backup_from_before_the_first_use_is_a_restore_too(shop: Business) -> None:
    """The owner began to use the app after the backup, so the restored database knows no records at all."""
    await command("after_restore")
    await in_thread(call_command, "ai", "on")
    phone = await (await App(shop).sign_in()).ready()
    page = await phone.do("GET", "/changes?after=57&generation=1")
    check(page["reload"] and page["restored_counter"] is not None, page)
    draft = await phone.draft(kind="invoice")
    check(draft["missing"] == ["numbers_not_confirmed"], draft)
    await phone.do("POST", "/restore/numbers", {"quote": 0, "invoice": 3, "credit_note": 0})
    check((await phone.issue(await phone.draft(kind="invoice")))["number"] == "INV-0004")


async def test_the_same_backup_twice_is_two_restores(shop: Business, database: dict[str, str]) -> None:
    phone, seen = await (await App(shop).sign_in()).ready(), []
    who = await tenant(shop)
    for minute in (0, 1):
        with psycopg.connect(database["admin"].rsplit("/", 1)[0] + "/" + database["name"]) as conn:
            conn.execute("UPDATE paperwork_syncstate SET generation = 1 WHERE tenant_id = %s", (who,))
        later = datetime.now(UTC) + timedelta(minutes=minute)
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr("paperwork.restoring.timezone.now", lambda later=later: later)
            await command("after_restore")
        seen.append((await phone.do("GET", "/changes?after=0"))["generation"])
    await in_thread(call_command, "ai", "on")
    check(1 < seen[0] < seen[1], seen)


async def test_a_job_is_not_invoiced_twice_after_a_restore(shop: Business, database: dict[str, str]) -> None:
    """Quote and invoice are both lost. The invoice still knows its quote."""
    phone = await (await App(shop).sign_in()).ready()
    who = await tenant(shop)
    counter = (await phone.do("GET", "/changes?after=0"))["cursor"]
    quote = await phone.issue(await phone.draft())
    await phone.mark(quote, "accepted")
    made = {"id": str(uuid4())}
    invoice = await phone.issue(await phone.do("POST", f"/documents/{quote['id']}/invoice", made))
    await shop.parts.jobs.idle()
    await in_thread(forget, database, who, [invoice["id"], quote["id"]], counter, {"quote": 1, "invoice": 1})
    await command("after_restore")
    await in_thread(call_command, "ai", "on")
    await phone.do("POST", "/restore/documents", claimed(quote))
    state = await phone.do("POST", "/restore/documents", claimed(invoice))
    await phone.do("POST", "/restore/numbers", {"quote": 1, "invoice": 1, "credit_note": 0})
    ids = {row["number"]: row["id"] for row in state["checks"]}
    page = (await shop.web.get(f"/restored/{ids['INV-0001']}")).text
    check("Made from" in page and "a quote that is not here" in page, page)
    check((await take_back(phone, state, ids["INV-0001"], 409))["error"] == "quote_missing")
    await take_back(phone, state, ids["Q-0001"])
    marked = {"document_id": quote["id"], "mark": "accepted"}
    asked = await phone.do("POST", "/restore/marks", marked)
    check(any(row["kind"] == "mark" for row in asked["checks"]), asked)
    left = await take_back(phone, state, ids["INV-0001"])
    check(left["checks"] == [], left)  # an invoice came from an accepted quote, so nobody has to say it
    late = await phone.do("POST", "/restore/marks", marked | {"document_id": quote["id"]})
    check(late["checks"] == [], late)
    back = await phone.do("GET", f"/documents/{invoice['id']}")
    check(back["from_quote_id"] == quote["id"], back)
    check((await phone.do("GET", f"/documents/{quote['id']}"))["state"] == "invoiced")
    second = await phone.do("POST", f"/documents/{quote['id']}/invoice", {"id": str(uuid4())}, 409)
    check(second["error"] == "has_an_invoice", second)


async def test_an_invoice_draft_comes_back_before_its_quote(shop: Business, database: dict[str, str]) -> None:
    """Drafts are sent at once, while the quote waits for the owner. Both must belong together again."""
    phone = await (await App(shop).sign_in()).ready()
    who = await tenant(shop)
    counter = (await phone.do("GET", "/changes?after=0"))["cursor"]
    quote = await phone.issue(await phone.draft())
    await phone.mark(quote, "accepted")
    await shop.parts.jobs.idle()
    await in_thread(forget, database, who, [quote["id"]], counter, {"quote": 1})
    await command("after_restore")
    await in_thread(call_command, "ai", "on")
    draft = await phone.draft(kind="invoice", from_quote_id=quote["id"])
    state = await phone.do("POST", "/restore/documents", claimed(quote))
    await phone.do("POST", "/restore/numbers", {"quote": 1, "invoice": 0, "credit_note": 0})
    waits = await phone.do("GET", f"/documents/{draft['id']}")
    check(waits["missing"] == ["restore_check_open"], waits)
    before = (await phone.do("GET", "/changes?after=0"))["cursor"]
    await take_back(phone, state, state["checks"][0]["id"])
    joined = await phone.do("GET", f"/documents/{draft['id']}")
    check(joined["from_quote_id"] == quote["id"], joined)
    told = await phone.do("GET", f"/changes?after={before}")
    check(draft["id"] in [row["id"] for row in told["changes"]], told)
    await phone.mark(quote, "accepted")
    second = await phone.do("POST", f"/documents/{quote['id']}/invoice", {"id": str(uuid4())}, 409)
    check(second["error"] == "has_an_invoice", second)
    await phone.issue(joined)
    check((await phone.do("GET", f"/documents/{quote['id']}"))["state"] == "invoiced")


async def test_a_mark_that_was_taken_back_is_asked_about(shop: Business, database: dict[str, str]) -> None:
    """The backup says "paid", and the owner had undone that since."""
    phone = await (await App(shop).sign_in()).ready()
    invoice = await phone.issue(await phone.draft(kind="invoice"))
    await phone.mark(invoice, "paid")
    await command("after_restore")
    undone = {"document_id": invoice["id"], "mark": "undo"}
    state = await phone.do("POST", "/restore/marks", undone)
    check(state["checks"][0]["says"] == "A device says that you took this mark back", state)
    check(state["checks"][0]["mark"] == "undo", state)
    check((await phone.do("GET", f"/documents/{invoice['id']}"))["state"] == "paid")
    state = await phone.do("POST", f"/restore/checks/{state['checks'][0]['id']}", {"apply": True})
    check((await phone.do("GET", f"/documents/{invoice['id']}"))["state"] == "issued", state)
    await phone.do("POST", "/restore/numbers", {"quote": 0, "invoice": 1, "credit_note": 0})
    other = await phone.issue(await phone.draft())
    nothing = await phone.do("POST", "/restore/marks", undone | {"document_id": other["id"]})
    check(nothing["checks"] == [], nothing)
    # The backup says "accepted", and a device knows that the customer declined after all.
    await phone.mark(other, "accepted")
    said = {"document_id": other["id"], "mark": "declined"}
    state = await phone.do("POST", "/restore/marks", said)
    await phone.do("POST", f"/restore/checks/{state['checks'][0]['id']}", {"apply": True})
    check((await phone.do("GET", f"/documents/{other['id']}"))["state"] == "declined")


async def test_a_cancelled_removal_stays_cancelled_after_a_restore(shop: Business) -> None:
    """The line "cancelled" can stand first, because a line is written again when the disk fails."""
    from connector.data import business
    from paperwork.leaving import open_request

    who = await tenant(shop)
    log = RemovalLog(shop.parts.store.folder)
    first, second = uuid4(), uuid4()

    def is_open() -> Any:
        with business(who):
            row = open_request(who)
            return row and row.pk

    log.add(who, "removal_cancelled", first)
    log.add(who, "removal_asked", first)
    await command("after_restore")
    check(await in_thread(is_open) is None)
    log.add(who, "removal_asked", second)
    await command("after_restore")
    check(await in_thread(is_open) == second)


async def test_a_new_draft_in_the_way_is_named(shop: Business, database: dict[str, str]) -> None:
    phone = await (await App(shop).sign_in()).ready()
    who = await tenant(shop)
    invoice = await phone.issue(await phone.draft(kind="invoice"))
    await shop.parts.jobs.idle()
    counter = (await phone.do("GET", "/changes?after=0"))["cursor"]
    wrong = {"reason": "Wrong tap"}
    credit = f"/documents/{invoice['id']}/credit"
    note = await phone.issue(await phone.do("POST", credit, wrong | {"id": str(uuid4())}))
    await shop.parts.jobs.idle()
    await in_thread(
        functools.partial(forget, database, who, [note["id"]], counter, {"credit_note": 1}, issued=invoice["id"])
    )
    await command("after_restore")
    await in_thread(call_command, "ai", "on")
    again = await phone.do("POST", credit, wrong | {"id": str(uuid4())})
    odd = claimed(note) | {"currency": "ZZZ"}
    check((await phone.do("POST", "/restore/documents", odd, 422))["error"] == "unsupported_currency")
    state = await phone.do("POST", "/restore/documents", claimed(note))
    await phone.do("POST", "/restore/numbers", {"quote": 0, "invoice": 1, "credit_note": 1})
    check((await take_back(phone, state, state["checks"][0]["id"], 409))["error"] == "other_draft")
    await phone.do("POST", f"/documents/{again['id']}/remove")
    await take_back(phone, state, state["checks"][0]["id"])
    check((await phone.do("GET", f"/documents/{invoice['id']}"))["state"] == "credited")
    # Another device still says that this invoice was paid. That is true and changes nothing any more.
    state = await phone.do("POST", "/restore/marks", {"document_id": invoice["id"], "mark": "paid"})
    done = await phone.do("POST", f"/restore/checks/{state['checks'][0]['id']}", {"apply": True})
    check(done["checks"] == [], done)
    check((await phone.do("GET", f"/documents/{invoice['id']}"))["state"] == "credited")


async def test_the_way_to_a_lost_document_survives_the_sign_in(shop: Business) -> None:
    fresh = httpx.AsyncClient(transport=httpx.ASGITransport(app=shop.app), base_url=ORIGIN)
    page = f"/restored/{uuid4()}"
    check((await fresh.get(page)).headers["location"] == "/signin?" + urlencode({"next": page}))


async def test_a_removal_is_written_down_however_long_it_takes(
    phone: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Otherwise a later restore would bring the record back."""
    from intake.models import Job

    parts, tries = phone.shop.parts, phone.shop.settings.job_tries + 1

    def full(*_: Any) -> None:
        raise OSError(28, "No space left on device")

    def hurry() -> int:
        return Job.objects.filter(target=UUID(phone.anna)).update(next_try=datetime.now(UTC) - timedelta(hours=1))

    with monkeypatch.context() as patch:
        patch.setattr(parts.removals, "add", full)
        patch.setitem(phone.shop.settings.__dict__, "job_retry_seconds", 60)
        await phone.do("POST", f"/customers/{phone.anna}/remove")
        for _ in range(tries):
            await parts.jobs.idle()
            check(await in_thread(hurry) == 1)
    await parts.jobs.idle()
    check(any(line["id"] == phone.anna for line in parts.removals.lines()))


async def test_without_a_restore_there_is_nothing_to_confirm(phone: App) -> None:
    numbers = {"quote": 5, "invoice": 5, "credit_note": 5}
    check((await phone.do("POST", "/restore/numbers", numbers, 422))["error"] == "no_restore")
    check((await phone.do("GET", "/restore"))["checks_open"] is False)


# A lost phone, on the operator's side


async def test_the_operator_helps_after_a_lost_phone(phone: App) -> None:
    shop = phone.shop
    page = await shop_prove(shop, "/account/codes")
    code = page.text.split("<li><code>")[1].split("</code>")[0]
    out = await command("lost_phone", "--email", shop.email, "--contact")
    check("No second contact" in out, out)
    with pytest.raises(CommandError):
        await command("lost_phone", "--email", shop.email, "--code", "0000-0000-0000-0000-0000")
    check((await phone.send("GET", "/me")).status_code == 200)
    # Somebody has typed password and code on a permission page and has not pressed "Allow" yet.
    waiting = App(shop)
    allow = await waiting.type_password(await waiting.start())
    out = await command("lost_phone", "--email", shop.email, "--code", code)
    check((await waiting.post(allow, "/app/allow", choice="allow")).status_code == 404)
    check("/welcome/" in out and code not in out, out)
    check((await phone.send("GET", "/me")).status_code == 401 and (await shop.web.get("/home")).status_code == 302)


async def test_new_keys_open_files_and_contacts_too(phone: App) -> None:
    from server.settings import VALUES

    await shop_prove(phone.shop, "/account/contact", contact="0113 496 0123")
    await phone.upload(photo(), "image/jpeg", picture := str(uuid4()))
    out = io.StringIO()
    await in_thread(call_command, "reseal", stdout=out)
    check("sealed with the first key" in out.getvalue() and VALUES is not None)
    check((await phone.send("GET", f"/files/{picture}")).content == photo())


async def test_figures_for_the_operator_hold_no_names(phone: App) -> None:
    out = io.StringIO()
    await in_thread(call_command, "figures", stdout=out)
    check('"waiting"' in out.getvalue() and phone.shop.name not in out.getvalue(), out.getvalue())


# Claude and the own list


async def test_claude_works_with_the_own_customer_list(phone: App) -> None:
    shop = phone.shop
    worked, found = await shop.ask("find_customers", words="anna")
    check(worked and [c["name"] for c in found["customers"]] == ["Anna Cole"], found)
    anna = found["customers"][0]["customer_id"]
    check(anna == phone.anna and (await shop.ask("get_customer", customer_id=anna))[0])
    check(not (await shop.ask("get_customer", customer_id="101"))[0])
    worked, asked = await shop.ask("request_booking", customer_id=anna, start=soon())
    check(worked, asked)
    await shop.decide(asked)
    check(len(shop.bookings()) == 1 and shop.bookings()[0]["summary"] == "Anna Cole")
    worked, asked = await shop.ask("request_new_customer", first_name="Ben", email="ben@example.test")
    check(worked and shop.data["contacts"] == {}, asked)
    await shop.decide(asked)
    check(await shop.result(asked) == "Done" and shop.data["contacts"] == {})
    names = [c["customer"]["name"] for c in await phone.changes() if c["kind"] == "customer"]
    check(sorted(names) == ["Anna Cole", "Ben"], names)
    check(not (await shop.ask("request_new_customer", first_name="Ben", email="BEN@example.test"))[0])


async def test_claude_asks_for_a_quote_draft_and_the_owner_decides(phone: App) -> None:
    shop = phone.shop
    worked, listed = await shop.ask("list_prices", words="tap")
    check(worked and listed["prices"][0]["price"] == "£89.50", listed)
    lines = [{"item_id": listed["prices"][0]["item_id"], "quantity": "2"}, {"name": "Old pipe", "quantity": "1"}]
    worked, asked = await shop.ask("request_quote_draft", customer_id=phone.anna, lines=lines, about="Taps")
    check(worked and "Quote draft for Anna Cole" in asked["what"], asked)
    check([c for c in await phone.changes() if c["kind"] == "document"] == [])
    page = (await shop.web.get(f"/actions/{asked['action_id']}")).text
    check("2 each x Kitchen tap" in page and "needs your price" in page and "None is sent" in page, page)
    await shop.decide(asked)
    check(await shop.result(asked) == "Done")
    made = [c["document"] for c in await phone.changes() if c["kind"] == "document"]
    check(len(made) == 1 and made[0]["made_by"] == "claude" and made[0]["state"] == "draft", made)
    check([line["price"] for line in made[0]["lines"]] == [8950, None], made)
    price = {"item_id": lines[0]["item_id"], "quantity": "1", "price": "1"}
    worked, answer = await shop.ask("request_quote_draft", customer_id=phone.anna, lines=[price])
    check(not worked or "price" not in str(answer.get("what")), answer)
    for wrong in (
        [{"item_id": str(uuid4()), "quantity": "1"}],
        [{"quantity": "1"}],
        [{"name": "x", "quantity": "0"}],
    ):
        check(not (await shop.ask("request_quote_draft", customer_id=phone.anna, lines=wrong))[0], wrong)


async def test_a_quote_for_a_hubspot_customer_makes_one_copy(shop: Business) -> None:
    phone = await (await App(shop).sign_in()).ready()
    await phone.profile(customer_source="hubspot")
    rahim = shop.add_contact("Rahim", "Uddin")
    for about in ("One", "Two"):
        line = {"item_id": phone.tap, "quantity": "1"}
        worked, asked = await shop.ask("request_quote_draft", customer_id=rahim, lines=[line], about=about)
        check(worked, asked)
        await shop.decide(asked)
        check(await shop.result(asked) == "Done")
    names = [c["customer"]["name"] for c in await phone.changes() if c["kind"] == "customer"]
    check(sorted(names) == ["Anna Cole", "Rahim Uddin"], names)


async def test_claude_reads_quotes_and_invoices(phone: App) -> None:
    shop = phone.shop
    quote = await phone.issue(await phone.draft())
    invoice = await phone.issue(await phone.draft(kind="invoice"))
    worked, found = await shop.ask("list_quotes")
    check(worked and [q["number"] for q in found["quotes"]] == ["Q-0001"] and "warning" not in found, found)
    await phone.mark(quote, "accepted")
    check((await shop.ask("list_quotes"))[1]["quotes"] == [])
    worked, found = await shop.ask("list_invoices")
    check(worked and found["invoices"][0]["total"] == "£107.40", found)
    await phone.mark(invoice, "paid")
    check((await shop.ask("list_invoices"))[1]["invoices"] == [])
    worked, found = await shop.ask("get_document", document_id=invoice["id"])
    check(worked and found["document"]["lines"][0]["name"] == "Kitchen tap", found)
    check((await shop.ask("list_follow_ups"))[1]["follow_ups"] == [])
    check(not (await shop.ask("get_document", document_id=str(uuid4())))[0])


def test_the_removal_log_survives_a_cut_line(tmp_path: Any) -> None:
    log = RemovalLog(tmp_path)
    log.add(uuid4(), "customer", uuid4())
    with open(tmp_path / "removals.log", "a", encoding="utf-8") as out:
        out.write('{"at": "20')
    check(len(log.lines()) == 1)
    log.trim(30)
    check(len(log.lines()) == 1)
    log.trim(-1)
    check(log.lines() == [])
