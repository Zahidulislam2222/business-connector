"""Everything the business owns here, in open formats: CSV files and the PDFs in one ZIP. Always available."""

from __future__ import annotations

import csv
import io
import tempfile
import zipfile
from collections.abc import Iterable, Iterator
from datetime import UTC
from typing import IO, Any
from uuid import UUID

from connector.data import business, record
from connector.models import Activity
from connector.settings import Settings
from intake.files import NotThere, Store
from intake.models import Capture, File

from .models import Customer, Document, DocumentLine, PriceItem, Profile, TaxRate

STEP = 500  # rows for one short database visit
DANGEROUS = ("=", "+", "-", "@", "\t", "\r")
README = """This is everything Business Connector keeps for your business.

customers.csv, prices.csv, tax-rates.csv, documents.csv, lines.csv, notes.csv, activity.csv
  Plain tables. Amounts are in whole units with two decimals, in the currency named beside them.
business.csv
  Your business details.
pdf/
  Every quote, invoice and credit note you issued.
photos/ and voice/
  The files of your job notes that were not deleted yet.

A cell that would start a formula in a spreadsheet has a ' in front.
This service is not tax software. Keep these records for as long as your tax office asks for.
"""


def safe(value: Any) -> Any:
    """A text that a spreadsheet would run as a formula gets a ' in front."""
    if isinstance(value, str) and value.startswith(DANGEROUS):
        return "'" + value
    return value


def amount(value: int | None) -> str:
    return "" if value is None else f"{value // 100}.{value % 100:02d}"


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


def table(zip_file: zipfile.ZipFile, name: str, columns: list[str], rows: Iterable[list[Any]]) -> None:
    with zip_file.open(name, "w") as raw, io.TextIOWrapper(raw, "utf-8-sig", newline="") as text:
        writer = csv.writer(text)
        writer.writerow(columns)
        for row in rows:
            writer.writerow([safe(value) for value in row])


def write_export(tenant: UUID, store: Store, out: IO[bytes]) -> None:
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as made:
        made.writestr("README.txt", README)
        with business(tenant):
            profile = Profile.objects.filter(tenant_id=tenant).first()
        fields = [
            *("legal_name", "trading_name", "address", "legal_address", "email", "phone", "tax_label"),
            *("tax_number", "currency", "prices_include_tax", "payment_words", "terms", "sign_off"),
        ]
        table(
            made, "business.csv", ["what", "value"], ([f, getattr(profile, f)] for f in fields) if profile else []
        )
        columns = ["name", "company", "email", "phone", "address", "notes"]
        customers = paged(tenant, Customer.objects.filter(removed_at=None))
        table(made, "customers.csv", columns, ([getattr(row, c) for c in columns] for row in customers))
        with business(tenant):
            rates = {row.pk: row for row in TaxRate.objects.all()}
        table(
            made,
            "tax-rates.csv",
            ["name", "percent"],
            ([row.name, row.percent] for row in rates.values() if row.removed_at is None),
        )
        table(
            made,
            "prices.csv",
            ["name", "unit", "price", "tax rate", "also called"],
            (
                [
                    r.name,
                    r.unit,
                    amount(r.price),
                    rates[r.tax_rate_id].name if r.tax_rate_id else "",
                    r.also_called,
                ]
                for r in paged(tenant, PriceItem.objects.filter(removed_at=None))
            ),
        )
        documents(made, tenant)
        files(made, tenant, store)
        table(
            made,
            "activity.csv",
            ["when (UTC)", "who", "what", "result"],
            (
                [
                    row.at.astimezone(UTC).isoformat(timespec="seconds"),
                    row.get_actor_display(),
                    row.action,
                    row.outcome,
                ]
                for row in paged(tenant, Activity.objects.all())
            ),
        )


def documents(made: zipfile.ZipFile, tenant: UUID) -> None:
    columns = [
        *(
            "id",
            "kind",
            "number",
            "state",
            "date",
            "due or valid until",
            "supply date",
            "customer",
            "customer address",
        ),
        *("about", "currency", "net", "tax", "total", "corrects", "from quote", "made by"),
    ]
    rows = Document.objects.filter(removed_at=None).select_related("corrects", "from_quote")

    def shown() -> Iterator[list[Any]]:
        for row in paged(tenant, rows):
            customer = row.customer_copy or {}
            yield [
                *(row.pk, row.kind, row.number or "", row.state, row.issued_on or "", row.due_on or ""),
                *(row.supply_on or "", customer.get("name", ""), customer.get("address", ""), row.about),
                *(row.currency, amount(row.net), amount(row.tax), amount(row.total)),
                *(row.corrects.number if row.corrects else "", row.from_quote.number if row.from_quote else ""),
                row.made_by,
            ]

    table(made, "documents.csv", columns, shown())
    names = ["document id", "position", "name", "quantity", "unit", "price", "tax name", "tax percent", "net"]
    lines = DocumentLine.objects.filter(document__removed_at=None)
    table(
        made,
        "lines.csv",
        names,
        (
            [
                *(row.document_id, row.position + 1, row.name, row.quantity, row.unit, amount(row.price)),
                *(row.tax_name, "" if row.tax_percent is None else row.tax_percent, amount(row.net)),
            ]
            for row in paged(tenant, lines)
        ),
    )


def files(made: zipfile.ZipFile, tenant: UUID, store: Store) -> None:
    notes = list(paged(tenant, Capture.objects.filter(removed_at=None)))
    table(
        made,
        "notes.csv",
        ["id", "recorded (UTC)", "typed", "heard", "voice file", "photo files"],
        (
            [
                *(row.pk, row.recorded_at.astimezone(UTC).isoformat(timespec="seconds"), row.text, row.heard),
                *(row.voice_id or "", " ".join(map(str, row.photo_ids))),
            ]
            for row in notes
        ),
    )
    with business(tenant):
        numbers = dict(Document.objects.exclude(pdf_id=None).values_list("pdf_id", "number"))
    folders = {"pdf": "pdf", "photo": "photos", "voice": "voice"}
    endings = {"pdf": "pdf", "photo": "jpg", "voice": "m4a"}
    for row in paged(tenant, File.objects.filter(gone_at=None)):
        if row.kind == "pdf" and row.pk not in numbers:
            continue
        name = f"{folders[row.kind]}/{numbers.get(row.pk, row.pk)}.{endings[row.kind]}"
        try:
            pieces = store.read(tenant, row.pk, row.stored_as, bytes(row.key_sealed))
            with made.open(name, "w") as target:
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
