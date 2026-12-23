"""Saving records that devices keep a copy of: one change counter, versions, removal marks, safe repeats.

Every function here runs inside `business(tenant)`.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any
from uuid import UUID

from django.db import connection
from django.db.models import Model
from django.utils import timezone

from connector.data import SYNC_LOCK, one_at_a_time, record
from connector.settings import Settings

from .models import Customer, Document, NumberCounter, PriceItem, Profile, PurgedId, Synced, SyncState, TaxRate
from .totals import CURRENCIES


class Refused(Exception):
    """A clear reason why something cannot be done. The code is part of the contract; the words are for people."""

    def __init__(self, code: str, words: str, status: int = 409, **more: Any) -> None:
        super().__init__(words)
        self.code, self.words, self.status, self.more = code, words, status, more


GONE = "This was removed on another device."
SENSITIVE = ("payment_words", "tax_number", "legal_name")
PREFIXES = {"quote": "Q-", "invoice": "INV-", "credit_note": "CN-"}


def next_change(tenant: UUID) -> int:
    """The next number of this business's change counter. Writers wait for each other, so it never goes back."""
    one_at_a_time(tenant, SYNC_LOCK)
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO paperwork_syncstate AS s"
            " (tenant_id, counter, generation, oldest_cursor, checks_open) VALUES (%s, 1, 1, 0, false)"
            " ON CONFLICT (tenant_id) DO UPDATE SET counter = s.counter + 1 RETURNING counter",
            [str(tenant)],
        )
        return int(cursor.fetchone()[0])


def sync_state(tenant: UUID) -> SyncState:
    return SyncState.objects.filter(tenant_id=tenant).first() or SyncState(tenant_id=tenant)


def stamp(row: Synced, tenant: UUID) -> None:
    row.change, row.updated_at = next_change(tenant), timezone.now()


def refuse_purged(record_id: UUID) -> None:
    if PurgedId.objects.filter(record=record_id).exists():
        raise Refused("removed_elsewhere", GONE, 410)


def claim_id[M: Model](table: type[M], tenant: UUID, record_id: UUID) -> M | None:
    """The locked row with this id, or None when the id is free. Writers of one business go one at a time, so a
    repeat that arrives together with the first one sees its result. An id of another business stays invisible
    here and is refused by the unique key (the API then answers "id_taken")."""
    one_at_a_time(tenant, SYNC_LOCK)
    row = table._default_manager.select_for_update().filter(pk=record_id).first()
    if row is None:
        refuse_purged(record_id)
    return row


def same(row: Model, values: dict[str, Any]) -> bool:
    return all(getattr(row, name) == value for name, value in values.items())


def save[S: Synced](table: type[S], tenant: UUID, record_id: UUID, base: int, values: dict[str, Any]) -> S:
    """Create or change one record. Sending the same thing again changes nothing; an old version is refused."""
    row = claim_id(table, tenant, record_id)
    if row is not None:
        if row.removed_at is not None:
            raise Refused("removed_elsewhere", GONE, 410)
        if same(row, values):
            return row
        if row.version != base:
            raise Refused("changed_elsewhere", "This was changed on another device.", current=row)
        for name, value in values.items():
            setattr(row, name, value)
        row.version += 1
        stamp(row, tenant)
        row.save()
        return row
    if base != 0:
        raise Refused("not_found", "This does not exist.", 404)
    row = table(id=record_id, tenant_id=tenant, change=0, **values)
    stamp(row, tenant)
    row.save(force_insert=True)
    return row


def remove(row: Synced, tenant: UUID) -> None:
    """A mark, so that every device learns of it. The row itself goes after a set time."""
    from intake.jobs import add_job

    if row.removed_at is None:
        row.removed_at = timezone.now()
        row.version += 1
        stamp(row, tenant)
        row.save()
        add_job(tenant, "log", row.pk, type(row).__name__.lower())


# Customers, prices and tax rates

LIMITS: dict[type[Synced], str] = {Customer: "customers_max", PriceItem: "prices_max", TaxRate: "prices_max"}
WORDS: dict[type[Synced], str] = {Customer: "customer", PriceItem: "price", TaxRate: "tax rate"}


def save_simple[S: Synced](
    table: type[S], tenant: UUID, record_id: UUID, base: int, values: dict[str, Any], settings: Settings
) -> S:
    before = table._default_manager.filter(pk=record_id).values_list("version", flat=True).first()
    if before is None and table._default_manager.filter(removed_at=None).count() >= getattr(
        settings, LIMITS[table]
    ):
        raise Refused("too_many", "The list is full.", 422)
    if (
        values.get("tax_rate_id")
        and not TaxRate.objects.filter(pk=values["tax_rate_id"], removed_at=None).exists()
    ):
        raise Refused("unknown_tax_rate", "This tax rate does not exist.", 422)
    row = save(table, tenant, record_id, base, values)
    if row.version != before:
        what = "Added a" if before is None else "Changed a"
        record(tenant, "owner", f"{what} {WORDS[table]}", "done", {"record": str(record_id)})
    return row


def remove_simple(table: type[Synced], tenant: UUID, record_id: UUID) -> None:
    one_at_a_time(tenant, SYNC_LOCK)
    row = table._default_manager.select_for_update().filter(pk=record_id).first()
    if row is None:
        if PurgedId.objects.filter(record=record_id).exists():
            return
        raise Refused("not_found", "This does not exist.", 404)
    if row.removed_at is not None:
        return
    if table is TaxRate and PriceItem.objects.filter(tax_rate_id=record_id, removed_at=None).exists():
        raise Refused("in_use", "Prices still use this tax rate. Change those first.")
    remove(row, tenant)
    record(tenant, "owner", f"Removed a {WORDS[table]}", "done", {"record": str(record_id)})


# The business's own details


def profile_of(tenant: UUID, settings: Settings, *, lock: bool = False) -> Profile:
    """The details, made with sensible values the first time somebody asks."""
    if lock:
        one_at_a_time(tenant, SYNC_LOCK)  # always before a row, so that two writers never wait for each other
    rows = Profile.objects.select_for_update() if lock else Profile.objects.all()
    found = rows.filter(tenant_id=tenant).first()
    if found:
        return found
    one_at_a_time(tenant, SYNC_LOCK)
    found = rows.filter(tenant_id=tenant).first()
    if found:
        return found
    row = Profile(
        tenant_id=tenant,
        change=0,
        quote_valid_days=settings.quote_valid_days,
        invoice_due_days=settings.invoice_due_days,
        remind_quote_days=settings.remind_quote_days,
        remind_invoice_days=settings.remind_invoice_days,
    )
    stamp(row, tenant)
    row.save(force_insert=True)
    for kind, prefix in PREFIXES.items():
        NumberCounter.objects.create(tenant_id=tenant, kind=kind, prefix=prefix)
    return row


def exact(value: Any) -> str:
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode()).hexdigest()


def details_fingerprint(tenant: UUID, base: int, values: dict[str, Any]) -> str:
    """What the owner approves when payment words, tax number or legal name change. The version is part of it, so
    an old approval cannot bring old details back."""
    return exact(["details", str(tenant), base, {name: values[name] for name in SENSITIVE}])


def save_profile(
    tenant: UUID, base: int, values: dict[str, Any], settings: Settings, *, approved: str | None
) -> Profile:
    """`approved` is the fingerprint the owner proved with the device key or on the web page, or None."""
    row = profile_of(tenant, settings, lock=True)
    if same(row, values):
        return row
    if row.version != base:
        raise Refused("changed_elsewhere", "The details were changed on another device.", current=row)
    if values["currency"] not in CURRENCIES:
        raise Refused("unknown_currency", "This currency is not supported yet.", 422)
    if values["currency"] != row.currency and Document.objects.filter(removed_at=None).exists():
        raise Refused("currency_in_use", "The currency cannot change while there are documents.")
    sensitive = [name for name in SENSITIVE if values[name] != getattr(row, name)]
    if sensitive:
        wanted = details_fingerprint(tenant, base, values)
        if approved != wanted:
            raise Refused(
                "approval_needed",
                "Approve the change of these details.",
                428,
                fingerprint=wanted,
                fields=sensitive,
            )
        # Somebody who only fills in empty details for the first time has nothing to be warned about.
        row.details_changed = row.details_changed or any(getattr(row, name) for name in sensitive)
    for name, value in values.items():
        setattr(row, name, value)
    row.version += 1
    stamp(row, tenant)
    row.save()
    words = "Changed payment or tax details" if sensitive else "Changed the business details"
    record(tenant, "owner", words, "done", {"fields": ", ".join(sensitive)} if sensitive else None)
    return row


def agree_to_ai(tenant: UUID, settings: Settings, *, on: bool, at: datetime) -> Profile:
    row = profile_of(tenant, settings, lock=True)
    if row.ai_on != on:
        row.ai_on = on
        row.ai_agreed_at = at if on and row.ai_agreed_at is None else row.ai_agreed_at
        row.version += 1
        stamp(row, tenant)
        row.save()
        record(tenant, "owner", "Agreed to AI drafts" if on else "Switched AI drafts off", "done")
    return row
