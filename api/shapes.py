"""Turns stored rows into what goes over the wire."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from connector.actions import lines as action_lines
from connector.actions import summary
from connector.models import Action
from connector.settings import Settings
from intake.captures import missing_files
from intake.models import Capture
from paperwork.documents import Shown, show
from paperwork.letters import not_printable
from paperwork.models import Customer, Document, Message, PriceItem, Profile, RestoreCheck, Synced, TaxRate
from paperwork.records import exact
from paperwork.reminders import is_expired

from . import wire
from .access import DeviceCaller
from .models import Device


def text_of(value: Decimal) -> str:
    return f"{value.normalize():f}"


def device(row: Device, this: UUID) -> wire.DeviceOut:
    return wire.DeviceOut(
        id=row.pk,
        name=row.name,
        platform=row.platform,
        created_at=row.created_at,
        last_used=row.last_used,
        this_one=row.pk == this,
        can_approve=row.approval_key is not None,
    )


def profile(row: Profile) -> wire.ProfileOut:
    names = [name for name in wire.ProfileOut.model_fields if name != "ai_agreed"]
    values = {name: getattr(row, name) for name in names}
    return wire.ProfileOut(**values, ai_agreed=row.ai_agreed_at is not None)


def customer(row: Customer) -> wire.CustomerOut:
    return wire.CustomerOut.model_validate(row)


def tax_rate(row: TaxRate) -> wire.TaxRateOut:
    return wire.TaxRateOut(id=row.pk, version=row.version, name=row.name, percent=text_of(row.percent))


def price(row: PriceItem) -> wire.PriceOut:
    return wire.PriceOut.model_validate(row)


def capture(row: Capture) -> wire.CaptureOut:
    values = {name: getattr(row, name) for name in wire.CaptureOut.model_fields if name != "missing_files"}
    return wire.CaptureOut(**values, missing_files=missing_files(row) if row.state == "uploading" else [])


def message(row: Message) -> wire.MessageOut:
    return wire.MessageOut.model_validate(row)


def document(row: Document, settings: Settings, today: date, own: Profile | None = None) -> wire.DocumentOut:
    seen: Shown = show(row, settings, own)
    lines = [
        wire.LineOut(
            id=line.pk,
            name=line.name,
            unit=line.unit,
            quantity=text_of(line.quantity),
            price_from=line.price_from,  # type: ignore[arg-type]
            price=line.price,
            item_id=line.item_id,
            tax_rate_id=line.tax_rate_id,
            tax_name=line.tax_name,
            tax_percent=text_of(line.tax_percent) if line.tax_percent is not None else None,
            amount=amount,
            net=line.net,
            newer_price=seen.newer_prices.get(line.pk),
        )
        for line, amount in zip(seen.lines, seen.totals.line_shown, strict=True)
    ]
    return wire.DocumentOut(
        id=row.pk,
        version=row.version,
        kind=row.kind,  # type: ignore[arg-type]
        state=row.state,  # type: ignore[arg-type]
        expired=is_expired(row, today),
        made_by=row.made_by,  # type: ignore[arg-type]
        number=row.number,
        customer_id=row.customer_id,
        customer=wire.CustomerWords(**seen.customer) if seen.customer else None,
        business=wire.BusinessWords(**seen.business),
        about=row.about,
        notes=row.notes,
        days=row.days,
        supply_on=row.supply_on,
        reason=row.reason,
        currency=row.currency,
        prices_include_tax=row.prices_include_tax,
        lines=lines,
        taxes=[wire.TaxSum(percent=text_of(g.percent), net=g.net, tax=g.tax) for g in seen.totals.groups],
        net=row.net,
        tax=row.tax,
        total=row.total,
        complete=seen.totals.complete,
        issued_on=row.issued_on,
        due_on=row.due_on,
        from_quote_id=row.from_quote_id,
        corrects_id=row.corrects_id,
        corrects_number=row.corrects.number if row.corrects else None,
        capture_id=row.capture_id,
        heard=wire.Heard.model_validate(row.heard) if row.heard else None,
        suggestion=wire.Heard.model_validate(row.suggestion) if row.suggestion else None,
        fingerprint=seen.fingerprint,
        missing=seen.missing,
        cannot_print=seen.cannot_print,
        details_changed=seen.details_changed,
        pdf_id=row.pdf_id,
        chased_on=row.chased_on,
        recovered=row.recovered,
    )


KINDS: dict[type[Synced], str] = {
    Profile: "profile",
    Customer: "customer",
    TaxRate: "tax_rate",
    PriceItem: "price",
    Document: "document",
    Capture: "capture",
    Message: "message",
}
SIMPLE: dict[type[Synced], Any] = {
    Profile: profile,
    Customer: customer,
    TaxRate: tax_rate,
    PriceItem: price,
    Capture: capture,
    Message: message,
}


def change(row: Synced, settings: Settings, today: date, own: Profile) -> wire.Change:
    kind = KINDS[type(row)]
    result = wire.Change(
        change=row.change,
        kind=kind,  # type: ignore[arg-type]
        id=row.pk,
        removed=row.removed_at is not None,
    )
    if row.removed_at is None:
        value = document(row, settings, today, own) if isinstance(row, Document) else SIMPLE[type(row)](row)
        setattr(result, kind, value)
    return result


def request(row: Action, who: DeviceCaller) -> wire.RequestOut:
    zone = who.owner.zone
    return wire.RequestOut(
        id=row.pk,
        what=summary(row.kind, row.payload, zone),
        details=action_lines(row.kind, row.payload, zone),
        state=row.get_state_display(),
        waiting=row.state == "waiting",
        message=row.message,
        expires_at=row.expires_at,
        fingerprint=row.payload_hash,
    )


def check(row: RestoreCheck) -> wire.CheckOut:
    if row.kind == "mark" and row.document is not None:
        word = row.claimed["mark"]
        said = f"A device says: {word}" if word != "undo" else "A device says that you took this mark back"
        number, says = row.document.number or "", said
    else:
        number = str(row.claimed["number"])
        says = f"A device still has this document for {row.claimed['customer']['name']}"
    return wire.CheckOut(
        id=row.pk,
        kind=row.kind,  # type: ignore[arg-type]
        document_id=row.document_id,
        number=number,
        mark=row.claimed["mark"] if row.kind == "mark" else None,
        says=says,
        fingerprint=exact(row.claimed) if row.kind == "document" else "",
        document=wire.LostDocument.model_validate(row.claimed) if row.kind == "document" else None,
        cannot_print=not_printable(row.claimed) if row.kind == "document" else [],
    )
