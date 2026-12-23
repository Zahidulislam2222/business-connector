"""Quotes, invoices and credit notes: drafts, issuing once, numbers, marks. Runs inside `business(tenant)`.

A model never reaches this file with a price or an approval: prices come from the price list or from what the
owner typed, and `issue` needs the owner and the fingerprint of exactly what was shown.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from django.db.models import F, Q, QuerySet
from django.utils import timezone

from connector.data import SYNC_LOCK, one_at_a_time, record
from connector.settings import Settings

from .letters import not_printable
from .models import (
    Customer,
    Document,
    DocumentLine,
    NumberCounter,
    PriceItem,
    Profile,
    RestoreCheck,
    TaxRate,
)
from .records import Refused, claim_id, exact, profile_of, refuse_purged, remove, stamp
from .totals import Item, Totals, work_out

PAPER_VERSION = 1  # the look of the PDF; the document remembers which one it was made with
TOTAL_MAX = 10**13
Kind, State, PriceFrom = Document.Kind, Document.State, DocumentLine.PriceFrom


@dataclass
class LineIn:
    """One line as the owner's device sent it. For a line from the price list, `price` is not read."""

    id: UUID
    name: str
    unit: str
    quantity: Decimal
    price_from: str
    price: int | None = None
    item_id: UUID | None = None
    tax_rate_id: UUID | None = None
    take_list_price: bool = False  # the owner chose the newer list price for this line


@dataclass
class DraftIn:
    kind: str
    customer_id: UUID | None
    about: str
    notes: str
    days: int
    supply_on: date | None
    lines: list[LineIn] = field(default_factory=list)
    capture_id: UUID | None = None
    from_quote_id: UUID | None = None


# What a document says


def business_words(profile: Profile) -> dict[str, Any]:
    return {
        "legal_name": profile.legal_name,
        "trading_name": profile.trading_name,
        "address": profile.address,
        "legal_address": profile.legal_address,
        "email": profile.email,
        "phone": profile.phone,
        "tax_label": profile.tax_label,
        "tax_number": profile.tax_number,
        "payment_words": profile.payment_words,
        "terms": profile.terms,
    }


def customer_words(customer: Customer | None) -> dict[str, Any] | None:
    if customer is None:
        return None
    return {name: getattr(customer, name) for name in ("name", "company", "address", "email", "phone")}


def lines_of(document: Document) -> list[DocumentLine]:
    return list(DocumentLine.objects.filter(document=document).order_by("position"))


def totals_of(document: Document, lines: list[DocumentLine]) -> Totals:
    items = [Item(line.quantity, line.price, line.tax_percent) for line in lines]
    return work_out(items, prices_include_tax=document.prices_include_tax)


def customer_of(document: Document) -> Customer | None:
    if document.customer_id is None:
        return None
    return Customer.objects.filter(pk=document.customer_id, removed_at=None).first()


def content(document: Document, lines: list[DocumentLine], profile: Profile, customer: Any) -> dict[str, Any]:
    """Everything the paper will say except its number and date. The fingerprint covers all of it."""
    corrected = document.corrects
    return {
        "id": str(document.pk),
        "kind": document.kind,
        "about": document.about,
        "notes": document.notes,
        "days": document.days,
        "supply_on": document.supply_on.isoformat() if document.supply_on else None,
        "reason": document.reason,
        "corrects": corrected.number if corrected else None,
        "currency": document.currency,
        "prices_include_tax": document.prices_include_tax,
        "sums": [document.net, document.tax, document.total],
        "lines": [
            [
                line.name,
                line.unit,
                f"{line.quantity.normalize():f}",
                line.price,
                line.tax_name,
                f"{line.tax_percent.normalize():f}" if line.tax_percent is not None else None,
                line.net,
            ]
            for line in lines
        ],
        "customer": customer,
        "business": business_words(profile),
    }


def missing(document: Document, lines: list[DocumentLine], profile: Profile, customer: Any) -> list[str]:
    """Why this draft cannot be issued yet, as codes that every app can explain."""
    found = []
    if not lines:
        found.append("no_lines")
    if any(line.price is None for line in lines):
        found.append("line_without_price")
    if customer is None:
        found.append("no_customer")
    elif document.kind != Kind.QUOTE and not customer["address"]:
        found.append("customer_without_address")
    if not profile.legal_name or not profile.address:
        found.append("business_details_missing")
    if not profile.tax_number and any(line.tax_percent is not None for line in lines):
        found.append("tax_number_missing")
    if not NumberCounter.objects.filter(kind=document.kind, confirmed=True).exists():
        found.append("numbers_not_confirmed")
    # A device holds this paper, or the quote behind it, as issued. Issuing now would give it a second number.
    waiting = [str(key) for key in (document.pk, document.lost_quote_id) if key]
    if RestoreCheck.objects.filter(kind="document", closed_at=None, claimed__id__in=waiting).exists():
        found.append("restore_check_open")
    return found


@dataclass
class Shown:
    """A document with all that a screen needs. For a draft, the fingerprint is made fresh every time."""

    document: Document
    lines: list[DocumentLine]
    totals: Totals
    customer: dict[str, Any] | None
    business: dict[str, Any]
    fingerprint: str
    missing: list[str]
    details_changed: bool
    cannot_print: list[str]
    newer_prices: dict[UUID, int]  # lines whose list price changed since the line was made


def show(document: Document, settings: Settings, profile: Profile | None = None) -> Shown:
    lines = lines_of(document)
    totals = totals_of(document, lines)
    if document.state != State.DRAFT:
        return Shown(
            document,
            lines,
            totals,
            document.customer_copy,
            document.business_copy or {},
            document.fingerprint,
            [],
            False,
            [],
            {},
        )
    profile = profile or profile_of(document.tenant_id, settings)
    customer = (
        document.customer_copy if document.kind == Kind.CREDIT_NOTE else customer_words(customer_of(document))
    )
    list_prices = dict(
        PriceItem.objects.filter(
            pk__in=[line.item_id for line in lines if line.price_from == PriceFrom.LIST], removed_at=None
        ).values_list("pk", "price")
    )
    newer = {
        line.pk: list_prices[line.item_id]
        for line in lines
        if line.price_from == PriceFrom.LIST
        and line.item_id in list_prices
        and list_prices[line.item_id] != line.price
        and document.kind != Kind.CREDIT_NOTE
    }
    words = content(document, lines, profile, customer)
    strange = not_printable(words)
    return Shown(
        document,
        lines,
        totals,
        customer,
        business_words(profile),
        exact(words),
        missing(document, lines, profile, customer) + (["letters_not_printable"] if strange else []),
        profile.details_changed,
        strange,
        newer,
    )


# Drafts


def priced_lines(document: Document, wanted: list[LineIn], before: dict[UUID, DocumentLine]) -> list[DocumentLine]:
    """Look up every price and tax rate here. What a device or a model says about a list price is ignored."""
    items = {i.pk: i for i in PriceItem.objects.filter(pk__in=[w.item_id for w in wanted if w.item_id])}
    rates = {r.pk: r for r in TaxRate.objects.filter(removed_at=None)}
    made = []
    for position, line in enumerate(wanted):
        price, source, tax_rate_id = line.price, line.price_from, line.tax_rate_id
        if source == PriceFrom.LIST:
            old, item = before.get(line.id), items.get(line.item_id) if line.item_id else None
            kept = old is not None and old.price_from == PriceFrom.LIST and old.item_id == line.item_id
            if kept and old is not None and not line.take_list_price:
                price = old.price  # a line keeps the price it was made with until the owner takes the newer one
            elif item is not None and item.removed_at is None:
                price = item.price
            else:
                raise Refused("unknown_item", "This price is no longer in the price list.", 422, line=str(line.id))
        elif source == PriceFrom.NONE:
            price = None
        elif price is None:
            raise Refused("price_missing", "Type a price for this line.", 422, line=str(line.id))
        rate = rates.get(tax_rate_id) if tax_rate_id else None
        if tax_rate_id and rate is None:
            raise Refused("unknown_tax_rate", "This tax rate does not exist.", 422, line=str(line.id))
        made.append(
            DocumentLine(
                id=line.id,
                tenant_id=document.tenant_id,
                document=document,
                position=position,
                item_id=line.item_id,
                name=line.name,
                unit=line.unit,
                quantity=line.quantity,
                price=price,
                price_from=source,
                tax_rate_id=tax_rate_id,
                tax_name=rate.name if rate else "",
                tax_percent=rate.percent if rate else None,
            )
        )
    return made


def put_lines(document: Document, lines: list[DocumentLine]) -> None:
    """Work out the sums and store lines and document together."""
    totals = totals_of(document, lines)
    if totals.total > TOTAL_MAX:
        raise Refused("too_large", "This total is too large.", 422)
    for line, net in zip(lines, totals.line_net, strict=True):
        line.net = net
    document.net, document.tax, document.total = totals.net, totals.tax, totals.total
    if document.version == 1 and document._state.adding:
        document.save(force_insert=True)
    else:
        DocumentLine.objects.filter(document=document).delete()
        document.save()
    taken = DocumentLine.objects.filter(pk__in=[line.pk for line in lines]).exists()
    if taken:
        raise Refused("id_taken", "A line id was already used.", 409)
    DocumentLine.objects.bulk_create(lines)


def same_draft(
    document: Document, lines: list[DocumentLine], draft: DraftIn, new: list[DocumentLine], *, seen_only: bool
) -> bool:
    """`seen_only`: after a restore two devices send the same lost draft as new. When the owner would see no
    difference, there is nothing to ask."""

    def shape(line: DocumentLine) -> tuple[Any, ...]:
        names: tuple[str, ...] = ("name", "unit", "price", "tax_name", "tax_percent")
        if not seen_only:
            names += ("pk", "item_id", "price_from", "tax_rate_id")
        return (*(getattr(line, name) for name in names), line.quantity)

    return all(
        getattr(document, name) == getattr(draft, name)
        for name in ("customer_id", "about", "notes", "days", "supply_on")
    ) and [shape(line) for line in lines] == [shape(line) for line in new]


def invoices_of(quote_id: UUID) -> QuerySet[Document]:
    """Also one that came back after a restore before its quote did."""
    ours = Q(from_quote=quote_id) | Q(lost_quote_id=quote_id, kind=Kind.INVOICE)
    return Document.objects.filter(ours, removed_at=None)


def quote_is_invoiced(tenant: UUID, quote: Document) -> None:
    """An invoice comes from an accepted quote. After a restore that mark may be missing, or wait for an answer."""
    if quote.state == State.ISSUED:
        move(tenant, quote, State.ACCEPTED)
    if quote.state == State.ACCEPTED:
        move(tenant, quote, State.INVOICED)
    asked = RestoreCheck.objects.filter(document=quote, kind="mark", closed_at=None, claimed__mark="accepted")
    asked.update(closed_at=timezone.now(), applied=True)


def open_quote(draft: DraftIn) -> Document | None:
    """A lost invoice draft that a device sends again after a restore keeps the link to its quote."""
    if draft.kind != Kind.INVOICE or draft.from_quote_id is None:
        return None
    states = (State.ISSUED, State.ACCEPTED, State.INVOICED)  # the mark "accepted" may be lost too
    if invoices_of(draft.from_quote_id).exists():
        raise Refused("has_an_invoice", "This quote already has an invoice.")
    return Document.objects.filter(pk=draft.from_quote_id, kind=Kind.QUOTE, state__in=states).first()


def save_draft(
    tenant: UUID, record_id: UUID, base: int, draft: DraftIn, settings: Settings, *, maker: str = "owner"
) -> Document:
    if draft.kind not in (Kind.QUOTE, Kind.INVOICE):
        raise Refused("wrong_kind", "A credit note is made from its invoice.", 422)
    if len(draft.lines) > settings.document_lines_max:
        raise Refused("too_many_lines", f"A document holds up to {settings.document_lines_max} lines.", 422)
    profile = profile_of(tenant, settings)
    document = claim_id(Document, tenant, record_id)
    if draft.customer_id and not Customer.objects.filter(pk=draft.customer_id, removed_at=None).exists():
        raise Refused("unknown_customer", "This customer does not exist.", 422)
    if document is None:
        if base != 0:
            raise Refused("not_found", "This does not exist.", 404)
        document = Document(
            id=record_id,
            tenant_id=tenant,
            change=0,
            kind=draft.kind,
            made_by=maker,
            currency=profile.currency,
            capture_id=free_note(draft.capture_id),
            from_quote=open_quote(draft),
        )
        if draft.kind == Kind.INVOICE and document.from_quote is None:
            document.lost_quote_id = draft.from_quote_id
        before: dict[UUID, DocumentLine] = {}
    else:
        if document.removed_at is not None:
            raise Refused("removed_elsewhere", "This draft was removed on another device.", 410)
        if document.state != State.DRAFT:
            raise Refused("already_issued", "This was already issued and cannot change.", current=document)
        if document.kind != draft.kind:
            raise Refused("wrong_kind", "A draft cannot become another kind of document.", 422)
        before = {line.pk: line for line in lines_of(document)}
    document.prices_include_tax = profile.prices_include_tax
    lines = priced_lines(document, draft.lines, before)
    if not document._state.adding:
        old = sorted(before.values(), key=lambda line: line.position)
        if same_draft(document, old, draft, lines, seen_only=base == 0):
            return document
        if document.version != base:
            raise Refused("changed_elsewhere", "This draft was changed on another device.", current=document)
        document.version += 1
    for name in ("customer_id", "about", "notes", "days", "supply_on"):
        setattr(document, name, getattr(draft, name))
    stamp(document, tenant)
    created = document._state.adding
    put_lines(document, lines)
    what = a_kind(document)
    if created:
        actor = {"owner": "owner", "ai": "ai", "claude": "owner"}[maker]
        record(tenant, actor, f"Made {what} draft", "done", ref(document))
    else:
        # The row security and the sums are already in place; one line in the list for each saved change.
        record(tenant, "owner", f"Changed {what} draft", "done", ref(document))
    return document


def free_note(capture_id: UUID | None) -> UUID | None:
    """One draft for one note: a second draft for the same note is refused."""
    if capture_id and Document.objects.filter(capture_id=capture_id, removed_at=None).exists():
        raise Refused("note_has_a_draft", "There is already a draft for this note.")
    return capture_id


def a_kind(document: Document) -> str:
    return "an invoice" if document.kind == Kind.INVOICE else f"a {document.get_kind_display().lower()}"


def ref(document: Document) -> dict[str, Any]:
    return {"document": str(document.pk), **({"number": document.number} if document.number else {})}


def locked(tenant: UUID, record_id: UUID) -> Document:
    one_at_a_time(tenant, SYNC_LOCK)
    document = Document.objects.select_for_update().filter(pk=record_id).first()
    if document is None:
        refuse_purged(record_id)
        raise Refused("not_found", "This does not exist.", 404)
    if document.removed_at is not None:
        raise Refused("removed_elsewhere", "This draft was removed.", 410)
    return document


def discard(tenant: UUID, record_id: UUID) -> None:
    one_at_a_time(tenant, SYNC_LOCK)
    document = Document.objects.select_for_update().filter(pk=record_id).first()
    if document is None:
        refuse_purged(record_id)
        raise Refused("not_found", "This does not exist.", 404)
    if document.state != State.DRAFT:
        raise Refused("already_issued", "This was already issued and cannot be removed.")
    if document.removed_at is None:
        remove(document, tenant)
        record(tenant, "owner", f"Removed {a_kind(document)} draft", "done", ref(document))


# Issuing


def issue(
    tenant: UUID,
    user_id: UUID,
    record_id: UUID,
    fingerprint: str,
    zone: ZoneInfo,
    settings: Settings,
    *,
    details_confirmed: bool,
) -> Document:
    """Give the number and freeze, once. The caller has checked that the owner approved this fingerprint.

    Asking again for a document that is already issued with the same content gives that document back.
    """
    from intake.jobs import add_job

    document = locked(tenant, record_id)
    if document.state != State.DRAFT:
        if document.fingerprint == fingerprint:
            return document
        raise Refused("already_issued", "This was already issued with other content.", current=document)
    profile = profile_of(tenant, settings, lock=True)
    shown = show(document, settings, profile)
    if shown.missing:
        raise Refused("not_ready", "This draft is not ready to be issued.", 422, missing=shown.missing)
    if shown.fingerprint != fingerprint:
        raise Refused("changed_elsewhere", "This is not what was shown. Look at it again.", current=document)
    if profile.details_changed and not details_confirmed:
        raise Refused("confirm_details", "Payment or tax details changed lately. Check them first.")
    counter = NumberCounter.objects.select_for_update().get(kind=document.kind)
    if document.kind == Kind.CREDIT_NOTE:
        move(tenant, locked(tenant, document.corrects_id), State.CREDITED)  # type: ignore[arg-type]
    if document.from_quote_id:
        quote_is_invoiced(tenant, locked(tenant, document.from_quote_id))
    now = timezone.now()
    today = now.astimezone(zone).date()
    document.state = State.ISSUED
    document.sequence, document.number = counter.next, f"{counter.prefix}{counter.next:04d}"
    document.issued_at, document.issued_by_id, document.issued_on = now, user_id, today
    document.due_on = today + timedelta(days=document.days) if document.kind != Kind.CREDIT_NOTE else None
    if document.kind != Kind.QUOTE and document.supply_on is None:
        document.supply_on = today
    document.customer_copy, document.business_copy = shown.customer, shown.business
    document.fingerprint, document.paper_version = fingerprint, PAPER_VERSION
    document.heard = document.suggestion = None
    document.version += 1
    stamp(document, tenant)
    document.save()
    NumberCounter.objects.filter(pk=counter.pk).update(next=F("next") + 1)
    if profile.details_changed:
        profile.details_changed = False
        profile.version += 1
        stamp(profile, tenant)
        profile.save()
        record(tenant, "owner", "Confirmed the changed payment or tax details", "done")
    record(
        tenant, "owner", f"Issued {document.get_kind_display().lower()} {document.number}", "done", ref(document)
    )
    add_job(tenant, "pdf", document.pk)
    return document


def move(tenant: UUID, document: Document, state: str) -> None:
    document.state = state
    document.version += 1
    stamp(document, tenant)
    document.save()


# Documents made from others


def copy_lines(source: Document, target: Document) -> list[DocumentLine]:
    lines = lines_of(source)
    for line in lines:
        line.pk, line.document, line._state.adding = uuid4(), target, True
    return lines


def make_invoice(tenant: UUID, quote_id: UUID, new_id: UUID, settings: Settings) -> Document:
    """A draft with the quote's lines at the quote's prices. The owner still looks at it and issues it."""
    quote = locked(tenant, quote_id)
    again = claim_id(Document, tenant, new_id)
    if again is not None and again.from_quote_id == quote_id:
        return again
    if again is not None:
        raise Refused("id_taken", "This id was already used.")
    if quote.kind != Kind.QUOTE or quote.state not in (State.ACCEPTED, State.INVOICED):
        raise Refused("quote_not_accepted", "Mark the quote as accepted first.")
    if invoices_of(quote_id).exists():
        raise Refused("has_an_invoice", "This quote already has an invoice.")
    profile = profile_of(tenant, settings)
    invoice = Document(
        id=new_id,
        tenant_id=tenant,
        change=0,
        kind=Kind.INVOICE,
        customer_id=quote.customer_id,
        about=quote.about,
        notes="",
        days=profile.invoice_due_days,
        currency=quote.currency,
        prices_include_tax=quote.prices_include_tax,
        from_quote=quote,
    )
    stamp(invoice, tenant)
    put_lines(invoice, copy_lines(quote, invoice))
    record(tenant, "owner", f"Made an invoice draft from quote {quote.number}", "done", ref(invoice))
    return invoice


def make_credit_note(tenant: UUID, invoice_id: UUID, new_id: UUID, reason: str) -> Document:
    """A credit note corrects the whole invoice. It is a draft until the owner issues it."""
    invoice = locked(tenant, invoice_id)
    again = claim_id(Document, tenant, new_id)
    if again is not None and again.corrects_id == invoice_id:
        return again
    if again is not None:
        raise Refused("id_taken", "This id was already used.")
    if invoice.kind != Kind.INVOICE or invoice.state not in (State.ISSUED, State.PAID):
        raise Refused("not_an_open_invoice", "Only an issued invoice can be credited.")
    if Document.objects.filter(corrects=invoice, removed_at=None).exists():
        raise Refused("has_a_credit_note", "This invoice already has a credit note.")
    note = Document(
        id=new_id,
        tenant_id=tenant,
        change=0,
        kind=Kind.CREDIT_NOTE,
        customer_id=invoice.customer_id,
        customer_copy=invoice.customer_copy,
        about=invoice.about,
        days=0,
        supply_on=invoice.supply_on,
        reason=reason,
        currency=invoice.currency,
        prices_include_tax=invoice.prices_include_tax,
        corrects=invoice,
    )
    stamp(note, tenant)
    put_lines(note, copy_lines(invoice, note))
    record(tenant, "owner", f"Made a credit note draft for {invoice.number}", "done", ref(note))
    return note


# Marks, set by hand

MARKS = {
    ("quote", "accepted"): (State.ISSUED, State.ACCEPTED),
    ("quote", "declined"): (State.ISSUED, State.DECLINED),
    ("invoice", "paid"): (State.ISSUED, State.PAID),
}


def mark(tenant: UUID, record_id: UUID, word: str) -> Document:
    """The owner says what happened. Doing it twice is the same as once. "undo" takes back a wrong mark."""
    document = locked(tenant, record_id)
    if word == "undo":
        if document.state in (State.ACCEPTED, State.DECLINED, State.PAID):
            old = document.get_state_display().lower()
            move(tenant, document, State.ISSUED)
            record(tenant, "owner", f"Undid the mark: {old}, {document.number}", "done", ref(document))
        elif document.state != State.ISSUED:
            raise Refused("cannot_undo", "This cannot be undone.")
        return document
    step = MARKS.get((document.kind, word))
    if step is None:
        raise Refused("wrong_mark", "This mark does not fit this document.", 422)
    before, after = step
    if document.state == after:
        return document
    if document.state != before:
        raise Refused("wrong_state", f"This is {document.get_state_display().lower()} now.", current=document)
    move(tenant, document, after)
    record(tenant, "owner", f"Marked {document.number} as {word}", "done", ref(document))
    return document


# After the paper is made


def set_pdf(tenant: UUID, record_id: UUID, file_id: UUID) -> None:
    document = locked(tenant, record_id)
    again = document.pdf_id is not None
    document.pdf_id = file_id
    document.version += 1
    stamp(document, tenant)
    document.save()
    if again:
        record(tenant, "system", f"Made the PDF of {document.number} again", "done", ref(document))
