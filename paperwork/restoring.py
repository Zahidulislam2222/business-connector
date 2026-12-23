"""After a backup was restored: devices still hold what the server lost, and the owner decides what counts."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from django.db import connection
from django.db.models import F, Max, Q
from django.utils import timezone

from connector.data import SYNC_LOCK, business, one_at_a_time, record
from connector.models import Tenant, User
from connector.settings import Settings
from intake.files import Store

from .documents import MARKS, State, invoices_of, mark, move, quote_is_invoiced, ref, totals_of
from .leaving import RemovalLog, open_request, remove_everything
from .models import (
    Customer,
    Document,
    DocumentLine,
    Message,
    NumberCounter,
    PriceItem,
    RemovalRequest,
    RestoreCheck,
    Synced,
    SyncState,
    TaxRate,
)
from .records import Refused, claim_id, exact, profile_of, remove, stamp, sync_state
from .totals import CURRENCIES, Totals

CHECKS_MAX = 2_000
# The document went on after this mark.
FURTHER = {
    ("accepted", State.INVOICED.value),
    ("paid", State.CREDITED.value),
    ("undo", State.INVOICED.value),
    ("undo", State.CREDITED.value),
}


def missing_numbers(tenant: UUID) -> dict[str, list[int]]:
    """Numbers below the counter that no document has. In normal work there are none."""
    found: dict[str, list[int]] = {}
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT c.kind, n FROM paperwork_numbercounter c, generate_series(1, c.next - 1) n"
            " WHERE c.tenant_id = %s AND NOT EXISTS (SELECT 1 FROM paperwork_document d"
            " WHERE d.tenant_id = c.tenant_id AND d.kind = c.kind AND d.sequence = n)"
            " ORDER BY c.kind, n LIMIT 5000",
            [str(tenant)],
        )
        for kind, number in cursor.fetchall():
            found.setdefault(kind, []).append(number)
    return found


def overview(tenant: UUID) -> dict[str, Any]:
    state = sync_state(tenant)
    gaps = missing_numbers(tenant)
    return {
        "restored_counter": state.restored_counter,
        "checks_open": state.checks_open,
        "numbers": [
            {
                "kind": row.kind,
                "prefix": row.prefix,
                "next": row.next,
                "confirmed": row.confirmed,
                "missing": [f"{row.prefix}{number:04d}" for number in gaps.get(row.kind, [])],
            }
            for row in NumberCounter.objects.order_by("kind")
        ],
        "checks": list(RestoreCheck.objects.filter(closed_at=None).order_by("at")),
    }


def need_restore(tenant: UUID) -> SyncState:
    state = sync_state(tenant)
    if state.restored_counter is None:
        raise Refused("no_restore", "There was no restore, so there is nothing to check.", 422)
    return state


def confirm_numbers(tenant: UUID, highest: dict[str, int], settings: Settings) -> None:
    """The owner says which number was the last one of each kind. A counter goes up, and only so far."""
    one_at_a_time(tenant, SYNC_LOCK)
    need_restore(tenant)
    for kind, last in highest.items():
        row = NumberCounter.objects.select_for_update().filter(kind=kind).first()
        if row is None:
            raise Refused("wrong_kind", "This kind of document does not exist.", 422)
        if row.confirmed:
            continue
        used = max(Document.objects.filter(kind=kind).aggregate(n=Max("sequence"))["n"] or 0, held(row))
        if last + 1 < row.next or last < used:
            raise Refused("number_too_low", f"The last number cannot be below {max(used, row.next - 1)}.", 422)
        if last + 1 > row.next + settings.number_jump_max:
            raise Refused("number_too_high", "That is far above the backup. Ask for help first.", 422)
        row.next, row.confirmed = last + 1, True
        row.save()
        record(tenant, "owner", f"Confirmed the last number: {row.prefix}{last:04d}", "done")


def sequence_of(counter: NumberCounter, number: str) -> int:
    """7 for "Q-0007", and 0 for a number that this business never gives."""
    digits = number.removeprefix(counter.prefix)
    found = int(digits) if digits.isascii() and digits.isdigit() and len(digits) < 9 else 0
    return found if number == f"{counter.prefix}{found:04d}" else 0


def held(counter: NumberCounter) -> int:
    """The highest number that a device still holds and that the owner did not turn down."""
    waiting = RestoreCheck.objects.filter(kind="document", claimed__kind=counter.kind)
    numbers = waiting.filter(Q(closed_at=None) | Q(applied=True)).values_list("claimed__number", flat=True)
    return max((sequence_of(counter, number) for number in numbers), default=0)


def claim_mark(tenant: UUID, document_id: UUID, word: str) -> None:
    """A device says that this document was accepted, declined or paid, or that such a mark was taken back
    ("undo"). The owner confirms it later."""
    one_at_a_time(tenant, SYNC_LOCK)
    need_restore(tenant)
    document = Document.objects.filter(pk=document_id).first()
    if document is None or (word != "undo" and (document.kind, word) not in MARKS):
        raise Refused("not_found", "This does not exist.", 404)
    if word == "undo" and document.state not in (State.ACCEPTED, State.DECLINED, State.PAID):
        return  # there is no mark to take back
    add_check(tenant, "mark", {"mark": word}, document)


def claim_document(tenant: UUID, claimed: dict[str, Any], settings: Settings) -> RestoreCheck:
    """A device holds an issued document that the server lost."""
    one_at_a_time(tenant, SYNC_LOCK)
    need_restore(tenant)
    if Document.objects.filter(pk=claimed["id"]).exclude(state=State.DRAFT).exists():
        raise Refused("already_there", "This document is not missing.")
    if claimed["currency"] not in CURRENCIES:
        raise Refused("unsupported_currency", "This service does not write papers in this currency.", 422)
    counter = NumberCounter.objects.select_for_update().filter(kind=claimed["kind"]).first()
    number = sequence_of(counter, str(claimed["number"])) if counter else 0
    if counter is None or number == 0:
        raise Refused("wrong_number", "This number does not fit your numbers.", 422)
    if number >= counter.next + settings.number_jump_max:
        raise Refused("number_too_high", "That is far above the backup. Ask for help first.", 422)
    found = add_check(tenant, "document", claimed, None)
    if found.closed_at is None and counter.confirmed and number >= counter.next:
        # A device came later than the owner's answer and knows a higher number. It must not be given twice.
        counter.confirmed = False
        counter.save()
    if found.closed_at is None:
        SyncState.objects.filter(tenant_id=tenant).update(checks_open=True)
    return found


def add_check(tenant: UUID, kind: str, claimed: dict[str, Any], document: Document | None) -> RestoreCheck:
    again = RestoreCheck.objects.filter(kind=kind, claimed=claimed, document=document).first()
    if again is not None:
        return again
    if RestoreCheck.objects.count() >= CHECKS_MAX:
        raise Refused("too_many", "Too many documents are waiting. Decide on those first.", 422)
    return RestoreCheck.objects.create(tenant_id=tenant, kind=kind, claimed=claimed, document=document)


def is_document(check_id: UUID) -> bool:
    return RestoreCheck.objects.filter(pk=check_id, kind="document", closed_at=None).exists()


def decide(tenant: UUID, user_id: UUID, check_id: UUID, *, apply: bool, approved: str | None = None) -> None:
    """`approved` is the fingerprint that the owner proved with the device key or on the web page. A document that
    is taken back is issued content, so it needs the same proof as issuing."""
    one_at_a_time(tenant, SYNC_LOCK)
    row = RestoreCheck.objects.select_for_update().filter(pk=check_id).first()
    if row is None:
        raise Refused("not_found", "This does not exist.", 404)
    if row.closed_at is not None:
        return
    if apply and row.kind == "mark" and (row.claimed["mark"], row.document.state) in FURTHER:  # type: ignore[union-attr]
        pass  # it was so, and more has happened since
    elif apply and row.kind == "mark":
        old = row.document.state  # type: ignore[union-attr]
        if {old, row.claimed["mark"]} == {State.ACCEPTED.value, State.DECLINED.value}:
            mark(tenant, row.document_id, "undo")  # type: ignore[arg-type]
        mark(tenant, row.document_id, row.claimed["mark"])  # type: ignore[arg-type]
    elif apply:
        if approved != exact(row.claimed):
            raise Refused("changed_elsewhere", "This is not what was shown. Look at it again.")
        take_back(tenant, user_id, row.claimed)
    row.closed_at, row.applied = timezone.now(), apply
    row.save()
    record(tenant, "owner", "Decided on a document after a restore", "done" if apply else "refused")


def day(claimed: dict[str, Any], name: str) -> date | None:
    return date.fromisoformat(claimed[name]) if claimed.get(name) else None


def rebuilt(tenant: UUID, claimed: dict[str, Any]) -> tuple[Document, list[DocumentLine], Totals]:
    """What a device holds, as a document with its lines and sums. Nothing is saved."""
    document = Document(
        id=UUID(claimed["id"]),
        tenant_id=tenant,
        change=0,
        kind=claimed["kind"],
        about=claimed["about"],
        notes=claimed["notes"],
        days=claimed["days"],
        supply_on=day(claimed, "supply_on"),
        reason=claimed["reason"],
        currency=claimed["currency"],
        prices_include_tax=claimed["prices_include_tax"],
        customer_copy=claimed["customer"],
    )
    lines = [
        DocumentLine(
            id=uuid4(),
            tenant_id=tenant,
            document=document,
            position=position,
            name=line["name"],
            unit=line["unit"],
            quantity=Decimal(line["quantity"]),
            price=line["price"],
            price_from="typed",
            tax_name=line["tax_name"],
            tax_percent=Decimal(line["tax_percent"]) if line["tax_percent"] is not None else None,
        )
        for position, line in enumerate(claimed["lines"])
    ]
    return document, lines, totals_of(document, lines)


def quote_of(claimed: dict[str, Any]) -> Document | None:
    """The quote behind a lost invoice, so that the same job is not invoiced twice."""
    quote_id = claimed.get("from_quote_id")
    if claimed["kind"] != "invoice" or not quote_id:
        return None
    quote = Document.objects.filter(pk=quote_id, kind="quote").exclude(state=State.DRAFT).first()
    if quote is None and RestoreCheck.objects.filter(
        kind="document", closed_at=None, claimed__id=quote_id, claimed__kind="quote"
    ):
        raise Refused("quote_missing", "The quote of this invoice waits too. Decide on the quote first.")
    return quote


def no_other(document: Document) -> None:
    """After the restore the owner may have started the same paper again."""
    others = Document.objects.filter(removed_at=None).exclude(pk=document.pk)
    if document.corrects is not None:
        others = others.filter(corrects=document.corrects)
    elif document.from_quote is not None:
        others = invoices_of(document.from_quote.pk).exclude(pk=document.pk)
    else:
        return
    other = others.first()
    if other is not None and other.state == State.DRAFT:
        raise Refused("other_draft", "You started a new draft for this. Discard that draft first.")
    if other is not None:
        raise Refused("already_replaced", f"{other.number} was already issued for this.")


def take_back(tenant: UUID, user_id: UUID, claimed: dict[str, Any]) -> Document:
    """Store a lost document again with its old number, only when its own lines give the same totals."""
    counter = NumberCounter.objects.filter(kind=claimed["kind"]).first()
    if counter is None or not counter.confirmed:
        raise Refused("numbers_not_confirmed", "Confirm your last numbers first.")
    sequence = sequence_of(counter, str(claimed["number"]))
    if not 0 < sequence < counter.next:
        raise Refused("wrong_number", "This number does not fit your numbers.", 422)
    if Document.objects.filter(kind=claimed["kind"], sequence=sequence).exists():
        raise Refused("number_in_use", "Another document already has this number.")
    # The backup may be from the time when this document was still a draft. Then the issued one takes its place.
    draft = claim_id(Document, tenant, UUID(claimed["id"]))
    if draft is not None and (draft.state != State.DRAFT or draft.kind != claimed["kind"]):
        raise Refused("already_there", "This document is not missing.")
    corrects = None
    if claimed["kind"] == "credit_note":
        corrects = Document.objects.filter(kind="invoice", number=claimed.get("corrects")).first()
        if corrects is None:
            raise Refused("invoice_missing", "Take back the invoice of this credit note first.")
    document, lines, totals = rebuilt(tenant, claimed)
    document.corrects, document.from_quote = corrects, quote_of(claimed)
    if not totals.complete or [totals.net, totals.tax, totals.total] != claimed["sums"]:
        raise Refused("sums_differ", "The lines do not add up to these totals. Decide by hand.", 422)
    for line, net in zip(lines, totals.line_net, strict=True):
        line.net = net
    document.net, document.tax, document.total = claimed["sums"]
    if draft is not None and document.from_quote is None:
        document.from_quote = draft.from_quote
    if document.kind == "invoice" and document.from_quote is None:
        document.lost_quote_id = claimed.get("from_quote_id") or (draft.lost_quote_id if draft else None)
    no_other(document)
    stamp(document, tenant)
    if draft is None:
        document.save(force_insert=True)
    else:
        DocumentLine.objects.filter(document=draft).delete()
        for name in ("created_at", "made_by", "customer_id", "capture_id"):
            setattr(document, name, getattr(draft, name))
        document.version = draft.version + 1
        document.save(force_update=True)
    DocumentLine.objects.bulk_create(lines)
    document.state, document.recovered = State.ISSUED, True
    document.sequence, document.number = sequence, claimed["number"]
    document.issued_at, document.issued_by_id = timezone.now(), user_id
    document.issued_on, document.due_on = day(claimed, "issued_on"), day(claimed, "due_on")
    document.business_copy = claimed["business"]
    document.fingerprint = exact(claimed)
    document.save()
    from intake.jobs import add_job

    add_job(tenant, "pdf", document.pk)
    if corrects is not None and corrects.state in (State.ISSUED, State.PAID):
        move(tenant, corrects, State.CREDITED)
    if document.from_quote is not None:
        quote_is_invoiced(tenant, document.from_quote)
    elif document.kind == "quote":
        join_invoice(tenant, document)
    record(tenant, "owner", f"Took back {document.number} after a restore", "done", ref(document))
    return document


def join_invoice(tenant: UUID, quote: Document) -> None:
    """The invoice came back before its quote. Now they belong together again."""
    invoice = invoices_of(quote.pk).first()
    if invoice is None:
        return
    if invoice.state != State.DRAFT:  # issued content stays as it is, so only the quote moves
        quote_is_invoiced(tenant, quote)
        return
    invoice.from_quote, invoice.lost_quote_id = quote, None
    stamp(invoice, tenant)
    invoice.save()


def close(tenant: UUID) -> None:
    """The owner is done checking. A device that never comes back cannot hold this open."""
    one_at_a_time(tenant, SYNC_LOCK)
    if SyncState.objects.filter(tenant_id=tenant, checks_open=True).update(checks_open=False):
        RestoreCheck.objects.filter(closed_at=None).update(closed_at=timezone.now())
        record(tenant, "owner", "Closed the check after a restore", "done")


# The step that runs once after a backup was put in place, before the app serves anything


def after_restore(store: Store, log: RemovalLog, settings: Settings) -> list[str]:
    """Runs with the table owner's account (deploy/restore.sh). Returns what was done, in words."""
    from intake.models import AiSwitch, SetAside, SpendMonth

    done = []
    lines = log.lines()
    for tenant in [UUID(line["tenant"]) for line in lines if line["kind"] == "business"]:
        if Tenant.objects.filter(pk=tenant).exists():
            remove_everything(tenant, store, log, really=True)
            done.append("removed a business again that was removed after the backup")
    again = 0
    for tenant in Tenant.objects.values_list("pk", flat=True):
        with business(tenant):
            one_at_a_time(tenant, SYNC_LOCK)
            # A business that had not used its records when the backup was made may have done so since.
            profile_of(tenant, settings)
            state = SyncState.objects.get(tenant_id=tenant)
            state.restored_counter, state.checks_open = state.counter, True
            # The time makes it new also when the same backup is put back twice.
            state.generation = max(state.generation + 1, int(timezone.now().timestamp()) // 60)
            state.save()
            NumberCounter.objects.update(confirmed=False)
            own = [line for line in lines if line["tenant"] == str(tenant)]
            # A line is written again when the disk fails, so "cancelled" can stand before its "asked".
            cancelled = [line for line in own if line["kind"] == "removal_cancelled"]
            over = {line["id"] for line in cancelled}
            for line in cancelled + [line for line in own if line["id"] not in over]:
                again += remove_again(tenant, line, settings)
            record(tenant, "system", "Restored from a backup", "done")
    done.append(f"{again} later removals were repeated")
    # What was set aside counts as spent, and AI stays off until the operator has compared the month's bill.
    for kept in SetAside.objects.all():
        SpendMonth.objects.filter(pk=kept.month_id).update(microdollars=F("microdollars") + kept.microdollars)
        kept.delete()
    AiSwitch.objects.update_or_create(pk=1, defaults={"on": False, "changed_at": timezone.now()})
    done.append("AI is off; compare the bill, then: manage.py ai on")
    return done


def remove_again(tenant: UUID, line: dict[str, Any], settings: Settings) -> int:
    from intake.captures import remove_capture, remove_photo
    from intake.models import Capture, File

    kind, target = line["kind"], UUID(line["id"])
    if kind == "removal_asked":
        at = datetime.fromisoformat(line["at"])
        if RemovalRequest.objects.filter(pk=target).exists() or open_request(tenant):
            return 0
        user = User.objects.filter(tenant_id=tenant).first()
        if user is None:
            return 0
        due = at + timedelta(days=settings.removal_wait_days)
        RemovalRequest.objects.create(id=target, tenant_id=tenant, asked_by=user, asked_at=at, due_at=due)
        return 1
    if kind == "removal_cancelled":
        return RemovalRequest.objects.filter(pk=target, cancelled_at=None).update(cancelled_at=timezone.now())
    if kind == "file":
        if not File.objects.filter(pk=target, kind="photo", gone_at=None).exists():
            return 0
        remove_photo(tenant, target)
        return 1
    if kind == "capture":
        if not Capture.objects.filter(pk=target, removed_at=None).exists():
            return 0
        remove_capture(tenant, target)
        return 1
    tables: dict[str, type[Synced]] = {
        "customer": Customer,
        "priceitem": PriceItem,
        "taxrate": TaxRate,
        "message": Message,
        "document": Document,
    }
    table = tables.get(kind)
    row = table._default_manager.filter(pk=target, removed_at=None).first() if table else None
    if row is None or (isinstance(row, Document) and row.state != State.DRAFT):
        return 0
    remove(row, tenant)
    return 1
