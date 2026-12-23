"""Everything the business owns here, in open formats: CSV files and the PDFs in one ZIP. Always available.

SHEETS says which stored column goes into which file. A test holds it against the database: a new column is added
here, or left out with a reason."""

from __future__ import annotations

import csv
import io
import json
import tempfile
import zipfile
from collections.abc import Callable, Iterable, Iterator
from datetime import UTC, date, datetime
from typing import IO, Any
from uuid import UUID

from django.db.models import Model

from api.models import Device, RecoveryCode, SecondContact
from connector.data import business, record
from connector.models import Action, Activity, BookingCalendar, Connection, Grant, Tenant, User
from connector.settings import Settings
from intake.files import NotThere, Store
from intake.models import AiUse, Capture, File

from .models import (
    Customer,
    Document,
    DocumentLine,
    Message,
    NumberCounter,
    PriceItem,
    Profile,
    RestoreCheck,
    TaxRate,
)

DANGEROUS = ("=", "+", "-", "@", "\t", "\r")
STEP = 500  # rows for one short database visit
README = """Everything that Business Connector keeps for your business. What is not in here is named at the end.

customers.csv, prices.csv, tax-rates.csv, documents.csv, lines.csv, messages.csv
  Your records. Amounts are in whole units with two decimals, in the currency named beside them.
notes.csv, files.csv
  Your job notes: what you typed and what was heard. And a list of all PDFs, photos and voice notes.
business.csv, numbers.csv
  Your business details and settings, and the next number of each kind of document.
account.csv, devices.csv, connections.csv, claude.csv
  Your account, the phones and PCs you allowed, your connected tools, and Claude's access.
requests.csv
  Every change that Claude asked for, with all its details and your decision.
activity.csv
  Everything that happened, with the search words Claude used.
restore-checks.csv
  After the server was put back from a backup: what your devices still had, and what you decided.
ai-use.csv
  How often AI worked for you, by day.
pdf/
  Your quotes, invoices and credit notes as they were issued. If one is not made yet, a small text file says so.
photos/ and voice/
  The files of your job notes that were not deleted yet.

Times are in UTC. A cell that would start a formula in a spreadsheet has a ' in front.
Some cells hold several values, written as JSON: {"name": "value"}.

Not in here:
- Your password, authenticator key and recovery codes, and the keys and codes of devices, tools and Claude. They
  would let whoever finds this file into your account.
- What your second contact is, for the same reason. The Account page shows it.
- Customers, prices, notes, drafts and messages that you removed. Their words can still stand in documents you
  issued, in Claude's requests and in restore checks, which are kept.
- What the service needs for itself: counters that protect the sign-in, what AI cost us, and answers it holds for
  some weeks in case an app asks twice. Those answers repeat the records above.
- Encrypted backups and the server log.

This service is not tax software. Keep these records for as long as your tax office asks for.
"""


def words(*names: str) -> dict[str, str]:
    """Columns that are called in the file as they are stored."""
    return {name.replace("_", " "): name for name in names}


SAVED = {"written": "created_at", "changed": "updated_at"}
# The name of each column in the file, and the stored column (or its words) that it shows.
SHEETS: dict[type[Model], dict[str, str]] = {
    Tenant: {"business": "name", "time zone": "timezone", "since": "created_at"},
    User: words("email") | {"sign-in since": "created_at", "last sign-in": "last_login"},
    BookingCalendar: {"booking calendar": "calendar_id"},
    Profile: words(
        *("legal_name", "trading_name", "address", "legal_address", "email", "phone", "tax_label", "tax_number"),
        *("currency", "prices_include_tax", "payment_words", "terms", "sign_off", "quote_valid_days"),
        *("invoice_due_days", "remind_quote_days", "remind_invoice_days", "messages", "customer_source"),
        *("ai_on", "ai_agreed_at"),
    )
    | SAVED,
    NumberCounter: words("kind", "prefix", "next"),
    Customer: words("id", "name", "company", "email", "phone", "address", "notes", "hubspot_id") | SAVED,
    TaxRate: words("id", "name", "percent") | SAVED,
    PriceItem: words("id", "name", "unit", "price", "also_called") | {"tax rate id": "tax_rate_id"} | SAVED,
    Document: words("id", "kind", "number", "state")
    | {"date": "issued_on", "due or valid until": "due_on", "supply date": "supply_on"}
    | words("about", "currency", "net", "tax", "total", "made_by", "notes", "reason", "days", "prices_include_tax")
    | {
        "customer id": "customer_id",
        "customer as printed": "customer_copy",
        "business as printed": "business_copy",
    }
    | {"corrects id": "corrects_id", "from quote id": "from_quote_id", "job note id": "capture_id"}
    | {"issued": "issued_at", "last reminder": "chased_on", "file id": "pdf_id"}
    | {"heard by AI": "heard", "later AI draft": "suggestion", "taken back after a restore": "recovered"}
    | SAVED,
    DocumentLine: words("document_id", "position", "name", "quantity", "unit", "price", "price_from")
    | words("tax_name", "tax_percent", "net"),
    Message: words("id", "document_id", "purpose", "state", "text", "made_by", "tone") | SAVED,
    Capture: words("id")
    | {"recorded": "recorded_at", "typed": "text", "heard": "heard", "voice file": "voice_id"}
    | {"photo files": "photo_ids", "state": "state", "problem": "problem", "customer id": "customer_id"}
    | {"document id": "document_id", "draft wanted": "wants_draft", "words deleted": "words_gone_at"}
    | SAVED,
    File: words("id", "kind", "media_type", "size", "sha256", "seconds")
    | {"saved": "created_at", "to be deleted": "delete_after", "deleted": "gone_at"},
    Action: {"id": "id", "asked": "created_at", "what": "get_kind_display", "details": "payload"}
    | {"state": "get_state_display", "open until": "expires_at", "decided": "decided_at"}
    | {"finished": "finished_at", "message": "message", "receipt": "receipt"},
    Activity: {
        "when": "at",
        "who": "get_actor_display",
        "what": "action",
        "result": "outcome",
        "details": "detail",
    },
    RestoreCheck: {"id": "id", "document id": "document_id", "kind": "kind", "what the device had": "claimed"}
    | {"asked": "at", "decided": "closed_at", "taken back": "applied"},
    Connection: {"tool": "provider", "name": "label", "state": "status", "since": "connected_at"},
    Grant: {"name": "client_name", "may": "scopes", "since": "created_at", "last used": "last_used"}
    | {"ended": "revoked_at"},
    Device: {"id": "id", "name": "name", "app": "client", "system": "platform", "allowed": "created_at"}
    | {"last used": "last_used", "removed": "removed_at"},
    AiUse: {"day": "day", "calls": "calls", "seconds of speech": "seconds", "drafts": "drafts"}
    | {"marked as wrong": "wrong"},
}
NOT_MADE = """This PDF is not made yet. Download everything again in some minutes.
If it is still missing then, open the document in the app and have the PDF made again.
"""
MONEY = {"price", "net", "tax", "total"}


def safe(value: Any) -> Any:
    """A text that a spreadsheet would run as a formula gets a ' in front."""
    if isinstance(value, str) and value.startswith(DANGEROUS):
        return "'" + value
    return value


def amount(value: int | None) -> str:
    return "" if value is None else f"{value // 100}.{value % 100:02d}"


def cell(row: Model, source: str) -> Any:
    value = getattr(row, source)
    if callable(value):
        value = value()
    if value is None:
        return ""
    if source == "position":
        return value + 1  # people count from 1
    if source in MONEY:
        return amount(value)
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat(timespec="seconds")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, list) and all(isinstance(one, str | UUID) for one in value):
        return " ".join(map(str, value))
    if isinstance(value, dict | list):
        return json.dumps(value, ensure_ascii=False, sort_keys=True) if value else ""
    return value


def paged(tenant: UUID, rows: Any, key: str = "pk") -> Iterator[Any]:
    """All rows in short steps, so that no database visit is long."""
    last: Any = None
    while True:
        with business(tenant):
            part = rows.order_by(key)
            if last is not None:
                part = part.filter(**{f"{key}__gt": last})
            found = list(part[:STEP])
        yield from found
        if len(found) < STEP:
            return
        last = found[-1].pk


def table(made: zipfile.ZipFile, name: str, columns: Iterable[str], rows: Iterable[list[Any]]) -> None:
    with made.open(name, "w") as raw, io.TextIOWrapper(raw, "utf-8-sig", newline="") as text:
        writer = csv.writer(text)
        writer.writerow(columns)
        for row in rows:
            writer.writerow([safe(value) for value in row])


def sheet[M: Model](
    made: zipfile.ZipFile,
    name: str,
    model: type[M],
    rows: Iterable[M],
    **more: Callable[[M], Any],
) -> None:
    """A row for each stored row. `more` are columns that are worked out, in front of the stored ones."""
    columns = SHEETS[model]
    table(
        made,
        name,
        [*(word.replace("_", " ") for word in more), *columns],
        ([*(work(row) for work in more.values()), *(cell(row, c) for c in columns.values())] for row in rows),
    )


def upright(row: Model | None) -> list[list[Any]]:
    """One stored row as two columns: what, value."""
    return [] if row is None else [[word, cell(row, source)] for word, source in SHEETS[type(row)].items()]


def write_export(tenant: UUID, store: Store, out: IO[bytes]) -> None:
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as made:
        made.writestr("README.txt", README)
        records(made, tenant)
        files(made, tenant, store)
        sheet(made, "activity.csv", Activity, paged(tenant, Activity.objects.all()))
        requests = paged(tenant, Action.objects.select_related("requested_by"))
        sheet(made, "requests.csv", Action, requests, asked_by=lambda row: row.requested_by.client_name)
        sheet(made, "restore-checks.csv", RestoreCheck, paged(tenant, RestoreCheck.objects.all()))
        account(made, tenant)


def records(made: zipfile.ZipFile, tenant: UUID) -> None:
    with business(tenant):
        profile = Profile.objects.filter(tenant_id=tenant).first()
        numbers = list(NumberCounter.objects.order_by("kind"))
        rates = {row.pk: row.name for row in TaxRate.objects.all()}
        names = dict(Customer.objects.filter(removed_at=None).values_list("pk", "name"))
    table(made, "business.csv", ["what", "value"], upright(profile))
    sheet(made, "numbers.csv", NumberCounter, numbers)
    sheet(made, "customers.csv", Customer, paged(tenant, Customer.objects.filter(removed_at=None)))
    sheet(made, "tax-rates.csv", TaxRate, paged(tenant, TaxRate.objects.filter(removed_at=None)))
    prices = paged(tenant, PriceItem.objects.filter(removed_at=None))
    sheet(made, "prices.csv", PriceItem, prices, tax_rate=lambda row: rates.get(row.tax_rate_id, ""))
    documents = Document.objects.filter(removed_at=None).select_related("corrects", "from_quote")
    sheet(
        made,
        "documents.csv",
        Document,
        paged(tenant, documents),
        customer=lambda row: (row.customer_copy or {}).get("name") or names.get(row.customer_id, ""),
        customer_address=lambda row: (row.customer_copy or {}).get("address", ""),
        corrects=lambda row: row.corrects.number if row.corrects else "",
        from_quote=lambda row: row.from_quote.number if row.from_quote else "",
    )
    lines = DocumentLine.objects.filter(document__removed_at=None)
    sheet(made, "lines.csv", DocumentLine, paged(tenant, lines))
    messages = Message.objects.filter(removed_at=None, document__removed_at=None).select_related("document")
    sheet(made, "messages.csv", Message, paged(tenant, messages), number=lambda row: row.document.number or "")


def account(made: zipfile.ZipFile, tenant: UUID) -> None:
    """The account itself. The tables of users, devices and Claude's access are outside row security, so every
    question here names the business."""
    with business(tenant):
        place = Tenant.objects.get(pk=tenant)
        users = list(User.objects.filter(tenant_id=tenant).order_by("created_at"))
        contacts = {row.user_id: row for row in SecondContact.objects.filter(user__tenant_id=tenant)}
        codes = [row.user_id for row in RecoveryCode.objects.filter(user__tenant_id=tenant, used_at=None)]
        calendar = BookingCalendar.objects.filter(tenant_id=tenant).first()
        tools = list(Connection.objects.filter(tenant_id=tenant).order_by("provider"))
        uses = list(AiUse.objects.order_by("day"))
    rows = upright(place) + upright(calendar)
    for user in users:
        contact = contacts.get(user.pk)
        rows += upright(user)
        rows += [["second contact since", cell(contact, "set_at") if contact else ""]]
        rows += [["recovery codes left", codes.count(user.pk)]]
    table(made, "account.csv", ["what", "value"], rows)
    sheet(made, "devices.csv", Device, paged(tenant, Device.objects.filter(tenant_id=tenant)))
    sheet(made, "connections.csv", Connection, tools)
    sheet(made, "claude.csv", Grant, paged(tenant, Grant.objects.filter(tenant_id=tenant)))
    sheet(made, "ai-use.csv", AiUse, uses)


def files(made: zipfile.ZipFile, tenant: UUID, store: Store) -> None:
    sheet(made, "notes.csv", Capture, paged(tenant, Capture.objects.filter(removed_at=None)))
    with business(tenant):
        issued = dict(Document.objects.exclude(number=None).values_list("number", "pdf_id"))
    numbers = {file: number for number, file in issued.items() if file}
    folders = {"pdf": "pdf", "photo": "photos", "voice": "voice"}
    endings = {"pdf": "pdf", "photo": "jpg", "voice": "m4a"}

    def place(row: File) -> str:
        if row.gone_at or (row.kind == "pdf" and row.pk not in numbers):
            return ""
        return f"{folders[row.kind]}/{numbers.get(row.pk, row.pk)}.{endings[row.kind]}"

    sheet(made, "files.csv", File, paged(tenant, File.objects.all()), file=place)
    for number, file in issued.items():
        if file is None:
            made.writestr(f"pdf/{number}.missing.txt", NOT_MADE)
    for row in paged(tenant, File.objects.filter(gone_at=None)):
        if not (name := place(row)):
            continue
        try:
            pieces = store.read(tenant, row.pk, row.stored_as, bytes(row.key_sealed))
            first = next(pieces, b"")  # a lost file shows here, before it leaves an empty one in the ZIP
            with made.open(name, "w") as target:
                target.write(first)
                for piece in pieces:
                    target.write(piece)
        except NotThere:
            made.writestr(name + ".missing.txt", "This file is missing.\n")


def export(tenant: UUID, store: Store, settings: Settings) -> IO[bytes]:
    """An open temporary file with the ZIP. It vanishes when it is closed."""
    store.folder.mkdir(parents=True, exist_ok=True)
    out = tempfile.TemporaryFile(dir=settings.files_dir)  # noqa: SIM115
    try:
        write_export(tenant, store, out)
        with business(tenant):
            record(tenant, "owner", "Exported everything", "done")
        out.seek(0)
    except BaseException:
        out.close()
        raise
    return out
