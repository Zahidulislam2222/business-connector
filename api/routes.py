"""Every address of the apps' API, in one table. The dispatcher, the contract file and the tests all use it."""

from __future__ import annotations

import functools
import hashlib
import heapq
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from django.utils import timezone
from pydantic import BaseModel

from connector.actions import NotPossible
from connector.data import SYNC_LOCK, business, in_db, one_at_a_time
from connector.models import Activity
from connector.parts import Parts
from intake import captures
from intake.models import AiUse, Capture
from paperwork import documents, messages, records, restoring
from paperwork.models import CommandKey, Customer, Document, Message, PriceItem, Profile, Synced, TaxRate
from paperwork.records import Refused
from paperwork.reminders import reminders, today_in
from paperwork.totals import CURRENCIES

from . import shapes, wire
from .access import DeviceCaller, approval_text, approved

Handler = Callable[..., BaseModel | Awaitable[BaseModel]]


@dataclass(frozen=True)
class Call:
    """One request: who asks, with what, and the app's parts."""

    who: DeviceCaller
    parts: Parts
    query: dict[str, str]

    @property
    def tenant(self) -> UUID:
        return self.who.owner.tenant_id


@dataclass(frozen=True)
class Address:
    method: str
    path: str
    handler: Handler
    takes: type[BaseModel] | None
    gives: type[BaseModel]
    about: str
    query: tuple[tuple[str, str], ...]
    pattern: re.Pattern[str]


ADDRESSES: list[Address] = []
ID = r"(?P<\1>[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})"


def at(
    method: str,
    path: str,
    gives: type[BaseModel],
    takes: type[BaseModel] | None = None,
    query: tuple[tuple[str, str], ...] = (),
) -> Callable[[Handler], Handler]:
    def add(handler: Handler) -> Handler:
        pattern = re.compile(re.sub(r"\{(\w+)\}", ID, path))
        about = " ".join((handler.__doc__ or "").split())
        ADDRESSES.append(Address(method, path, handler, takes, gives, about, query, pattern))
        return handler

    return add


def inside(handler: Callable[..., BaseModel]) -> Callable[..., BaseModel]:
    """Run in one transaction in which only this business's rows exist."""

    @functools.wraps(handler)
    def run(call: Call, *values: Any, **ids: Any) -> BaseModel:
        with business(call.tenant):
            return handler(call, *values, **ids)

    return run


def once(call: Call, key: UUID, body: BaseModel, name: str, work: Callable[[], BaseModel]) -> BaseModel:
    """A command with a key runs once. A repeat gets the first answer; the same key for something else is
    refused."""
    one_at_a_time(call.tenant, SYNC_LOCK)
    # A signature differs each time it is made, also over the same words, so it is not part of the comparison.
    content = body.model_dump_json(exclude={"approval": {"signature"}})
    body_hash = hashlib.sha256(f"{name}\n{content}".encode()).digest()
    before = CommandKey.objects.filter(key=key).first()
    if before is not None:
        if bytes(before.body_hash) != body_hash:
            raise Refused("key_reused", "This key was already used for something else.", 409)
        return Stored(before.answer)
    answer = work()
    CommandKey.objects.create(
        tenant_id=call.tenant, key=key, body_hash=body_hash, status=200, answer=answer.model_dump(mode="json")
    )
    return answer


class Stored(BaseModel):
    """An answer that was given before, word for word."""

    def __init__(self, answer: Any) -> None:
        super().__init__()
        self._answer = answer

    _answer: Any

    def model_dump_json(self, **options: Any) -> str:
        import json

        return json.dumps(self._answer, ensure_ascii=False)


def today(call: Call) -> Any:
    return today_in(call.who.owner.zone)


def shown(call: Call, document: Document) -> wire.DocumentOut:
    return shapes.document(document, call.parts.settings, today(call))


APPROVAL_PAGES = {
    "issue": "/documents/{}",
    "details": "/business",
    "request": "/actions/{}",
    "restore": "/restored/{}",
}


def prove(call: Call, command: str, target: str, approval: wire.Approval | None) -> None:
    """The owner unlocked this device and approved exactly this. A token alone never gets past here."""
    device = call.who.device
    if device.approval_key is None:
        raise Refused(
            "use_web_page",
            "This device cannot approve. Do it on the web page.",
            403,
            page=call.parts.settings.public_url + APPROVAL_PAGES[command].format(target),
        )
    if approval is None:
        raise Refused("approval_needed", "Approve this with the screen lock of your device.", 428)
    text = approval_text(command, target, approval.fingerprint, str(approval.key))
    if not approved(device, approval.signature, text):
        raise Refused("approval_not_valid", "This approval is not valid. Try again.", 403)


# Who and what


@at("GET", "/me", wire.Me)
def me(call: Call) -> BaseModel:
    """The signed-in owner and this device."""
    owner, settings = call.who.owner, call.parts.settings
    recovery = call.parts.apps.recovery_state(owner)
    return wire.Me(
        email=owner.email,
        business=owner.business,
        timezone=owner.zone.key,
        device=shapes.device(call.who.device, call.who.device.pk),
        codes_left=recovery["codes_left"],
        has_second_contact=recovery["has_contact"],
        account_page=settings.public_url + "/account",
        support_email=settings.support_email,
    )


@at("GET", "/config", wire.Config)
def config(call: Call) -> BaseModel:
    """Limits and switches. Apps read them here, so a change needs no new app version."""
    settings, why_not = call.parts.settings, call.parts.gateway.why_not(call.tenant)
    with business(call.tenant):
        use = AiUse.objects.filter(day=timezone.now().date()).first()
    return wire.Config(
        server_time=timezone.now(),
        voice_max_bytes=settings.voice_max_bytes,
        voice_max_seconds=settings.voice_max_seconds,
        photo_max_bytes=settings.photo_max_bytes,
        photos_per_note=settings.photos_per_note,
        lines_max=settings.document_lines_max,
        currencies=list(CURRENCIES),
        uploads_open=call.parts.store.room_left(),
        ai=wire.AiState(
            ready=not why_not,
            why_not=why_not,
            speech_company=settings.speech_company,
            writing_company=settings.draft_company,
            calls_today=use.calls if use else 0,
            calls_a_day=settings.ai_calls_per_day,
        ),
        privacy_page=settings.public_url + "/privacy",
        help_page=settings.public_url + "/help",
        removal_page=settings.public_url + "/account/remove",
    )


@at("GET", "/devices", wire.Devices)
def devices(call: Call) -> BaseModel:
    """Every signed-in device of this owner."""
    rows = call.parts.apps.devices(call.who.owner)
    return wire.Devices(devices=[shapes.device(row, call.who.device.pk) for row in rows])


@at("POST", "/devices/{device_id}/remove", wire.Done)
def remove_device(call: Call, device_id: UUID) -> BaseModel:
    """End a device's access at once, and every web session of this owner. Removing this device signs it out."""
    call.parts.apps.remove(call.who.owner, device_id)
    return wire.Done()


# Business details


@at("GET", "/profile", wire.ProfileOut)
@inside
def get_profile(call: Call) -> BaseModel:
    """The business's own details."""
    return shapes.profile(records.profile_of(call.tenant, call.parts.settings))


@at("PUT", "/profile", wire.ProfileOut, wire.ProfileSave)
@inside
def put_profile(call: Call, body: wire.ProfileSave) -> BaseModel:
    """Save the details. When payment words, tax number or legal name change, the first answer is
    `approval_needed` with a fingerprint; sign it (command `details`, target `profile`) and send again."""
    values = body.profile.model_dump()
    done = None
    if body.approval is not None:
        prove(call, "details", "profile", body.approval)
        done = body.approval.fingerprint
    row = records.save_profile(call.tenant, body.version, values, call.parts.settings, approved=done)
    return shapes.profile(row)


@at("POST", "/profile/ai", wire.ProfileOut, wire.Switch)
@inside
def switch_ai(call: Call, body: wire.Switch) -> BaseModel:
    """The owner read what is sent to which company and agreed, or switches AI off."""
    row = records.agree_to_ai(call.tenant, call.parts.settings, on=body.on, at=timezone.now())
    return shapes.profile(row)


# Simple records


def simple(name: str, table: type[Synced], takes: type[BaseModel], gives: type[BaseModel], shape: Any) -> None:
    @inside
    def put(call: Call, body: Any, record_id: UUID) -> BaseModel:
        values = body.model_dump(exclude={"version"})
        if "percent" in values:
            from decimal import Decimal

            values["percent"] = Decimal(values["percent"])
        row = records.save_simple(table, call.tenant, record_id, body.version, values, call.parts.settings)
        return shape(row)  # type: ignore[no-any-return]

    @inside
    def remove(call: Call, record_id: UUID) -> BaseModel:
        records.remove_simple(table, call.tenant, record_id)
        return wire.Done()

    put.__doc__ = "Create (version 0) or change one record. Sending the same again changes nothing."
    remove.__doc__ = "Mark as removed. Issued documents keep their own copy."
    at("PUT", f"/{name}/{{record_id}}", gives, takes)(put)
    at("POST", f"/{name}/{{record_id}}/remove", wire.Done)(remove)


simple("customers", Customer, wire.CustomerIn, wire.CustomerOut, shapes.customer)
simple("tax-rates", TaxRate, wire.TaxRateIn, wire.TaxRateOut, shapes.tax_rate)
simple("prices", PriceItem, wire.PriceIn, wire.PriceOut, shapes.price)


# Notes


@at("PUT", "/captures/{capture_id}", wire.CaptureOut, wire.CaptureIn)
@inside
def put_capture(call: Call, body: wire.CaptureIn, capture_id: UUID) -> BaseModel:
    """Save a job note. It may come before or after its files; the draft starts when all are there."""
    wanted = captures.CaptureIn(**body.model_dump())
    return shapes.capture(captures.save_capture(call.tenant, capture_id, wanted, call.parts.settings))


@at("POST", "/captures/{capture_id}/again", wire.CaptureOut)
@inside
def capture_again(call: Call, capture_id: UUID) -> BaseModel:
    """Try the draft again."""
    return shapes.capture(captures.try_again(call.tenant, capture_id))


@at("POST", "/captures/{capture_id}/stop", wire.CaptureOut)
@inside
def capture_stop(call: Call, capture_id: UUID) -> BaseModel:
    """Stop a running draft. The note is kept."""
    return shapes.capture(captures.stop(call.tenant, capture_id))


@at("POST", "/captures/{capture_id}/remove", wire.Done)
@inside
def capture_remove(call: Call, capture_id: UUID) -> BaseModel:
    """Remove a note with its voice and photos."""
    captures.remove_capture(call.tenant, capture_id)
    return wire.Done()


# Documents


@at("GET", "/documents/{document_id}", wire.DocumentOut)
@inside
def get_document(call: Call, document_id: UUID) -> BaseModel:
    """One document as it is now, with a fresh fingerprint while it is a draft."""
    row = Document.objects.select_related("corrects").filter(pk=document_id, removed_at=None).first()
    if row is None:
        records.refuse_purged(document_id)
        raise Refused("not_found", "This does not exist.", 404)
    return shown(call, row)


@at("PUT", "/documents/{document_id}", wire.DocumentOut, wire.DocumentIn)
@inside
def put_document(call: Call, body: wire.DocumentIn, document_id: UUID) -> BaseModel:
    """Create or change a draft. The server looks up list prices, works out the sums and makes the fingerprint."""
    from decimal import Decimal

    values = body.model_dump(exclude={"version", "lines"})
    lines = [documents.LineIn(**(line.model_dump() | {"quantity": Decimal(line.quantity)})) for line in body.lines]
    if len({line.id for line in lines}) != len(lines):
        raise Refused("id_taken", "Two lines have the same id.", 422)
    draft = documents.DraftIn(**values, lines=lines)
    return shown(call, documents.save_draft(call.tenant, document_id, body.version, draft, call.parts.settings))


@at("POST", "/documents/{document_id}/remove", wire.Done)
@inside
def discard_document(call: Call, document_id: UUID) -> BaseModel:
    """Discard a draft. An issued document can never be removed."""
    documents.discard(call.tenant, document_id)
    return wire.Done()


@at("POST", "/documents/{document_id}/issue", wire.DocumentOut, wire.IssueIn)
@inside
def issue_document(call: Call, body: wire.IssueIn, document_id: UUID) -> BaseModel:
    """Give the number and freeze, once. Sign the fingerprint that came with the draft (command `issue`)."""
    prove(call, "issue", str(document_id), body.approval)

    def work() -> BaseModel:
        owner = call.who.owner
        row = documents.issue(
            call.tenant,
            owner.user_id,
            document_id,
            body.approval.fingerprint,
            owner.zone,
            call.parts.settings,
            details_confirmed=body.details_confirmed,
        )
        return shown(call, row)

    return once(call, body.approval.key, body, f"issue {document_id}", work)


@at("POST", "/documents/{document_id}/invoice", wire.DocumentOut, wire.NewId)
@inside
def invoice_from_quote(call: Call, body: wire.NewId, document_id: UUID) -> BaseModel:
    """Make an invoice draft from an accepted quote, at the quote's prices."""
    return shown(call, documents.make_invoice(call.tenant, document_id, body.id, call.parts.settings))


@at("POST", "/documents/{document_id}/credit", wire.DocumentOut, wire.CreditIn)
@inside
def credit_invoice(call: Call, body: wire.CreditIn, document_id: UUID) -> BaseModel:
    """Make a credit note draft that corrects the whole invoice."""
    return shown(call, documents.make_credit_note(call.tenant, document_id, body.id, body.reason))


@at("POST", "/documents/{document_id}/mark", wire.DocumentOut, wire.MarkIn)
@inside
def mark_document(call: Call, body: wire.MarkIn, document_id: UUID) -> BaseModel:
    """Say what happened: accepted, declined, paid, or undo a wrong mark."""
    return once(
        call,
        body.key,
        body,
        f"mark {document_id}",
        lambda: shown(call, documents.mark(call.tenant, document_id, body.mark)),
    )


@at("POST", "/documents/{document_id}/wrong", wire.Done)
@inside
def draft_was_wrong(call: Call, document_id: UUID) -> BaseModel:
    """Report that an AI draft was wrong. Only counted; no content is kept."""
    captures.said_wrong(call.tenant, document_id)
    return wire.Done()


@at("POST", "/documents/{document_id}/pdf", wire.Done)
@inside
def pdf_again(call: Call, document_id: UUID) -> BaseModel:
    """Ask for the PDF again when it is missing. It is made only if the file is really gone."""
    from intake.jobs import add_job

    if not Document.objects.filter(pk=document_id).exclude(state="draft").exists():
        raise Refused("not_issued", "Issue the document first.")
    add_job(call.tenant, "pdf", document_id)
    return wire.Done()


# Messages and reminders


@at("POST", "/documents/{document_id}/message", wire.MessageOut, wire.MessageIn)
@inside
def write_message(call: Call, body: wire.MessageIn, document_id: UUID) -> BaseModel:
    """Draft a message. The owner's own words come at once; an AI text arrives by sync. Nothing is sent."""
    row = messages.write(
        call.tenant,
        document_id,
        body.id,
        body.purpose,
        call.parts.settings,
        by_ai=body.by_ai,
        tone=body.tone,
    )
    return shapes.message(row)


@at("POST", "/messages/{message_id}/shared", wire.MessageOut)
@inside
def message_shared(call: Call, message_id: UUID) -> BaseModel:
    """The owner shared it with the device's own share function."""
    return shapes.message(messages.shared(call.tenant, message_id, call.who.owner.zone))


@at("GET", "/reminders", wire.Reminders)
@inside
def get_reminders(call: Call) -> BaseModel:
    """Quotes without an answer and invoices past their date."""
    found = reminders(call.tenant, call.who.owner.zone, call.parts.settings)
    return wire.Reminders(
        reminders=[
            wire.ReminderOut(
                document_id=r.document.pk,
                kind=r.kind,  # type: ignore[arg-type]
                number=r.document.number or "",
                customer=str((r.document.customer_copy or {}).get("name", "")),
                total=r.document.total,
                currency=r.document.currency,
                days=r.days,
            )
            for r in found
        ],
        marks_may_be_missing=records.sync_state(call.tenant).checks_open,
    )


# Sync


def whole_number(text: str, usual: int, least: int, most: int) -> int:
    if not text:
        return usual
    if not re.fullmatch(r"-?[0-9]{1,18}", text):
        raise Refused("bad_request", "This is not a number.", 422)
    return min(max(int(text), least), most)


@at(
    "GET",
    "/changes",
    wire.Changes,
    query=(
        ("after", "The cursor of the last page, exactly as it came (it can be negative); 0 at first"),
        ("generation", "The one the device knows"),
    ),
)
@inside
def changes(call: Call) -> BaseModel:
    """Everything that changed after the cursor, oldest first. Removals come as marks."""
    settings = call.parts.settings
    own = records.profile_of(call.tenant, settings)
    state = records.sync_state(call.tenant)
    # While a device loads for the first time its cursor is negative. Such a device starts from today's records,
    # so an old removal that was purged is nothing it could miss. A device that stood still for longer can.
    cursor = whole_number(call.query.get("after", ""), 0, -(2**62), 2**62)
    loading, after = cursor <= 0, abs(cursor)
    generation = whole_number(call.query.get("generation", ""), state.generation, 0, 2**31)
    base: dict[str, Any] = {"generation": state.generation, "restored_counter": state.restored_counter}
    if generation != state.generation or after > state.counter or (not loading and after < state.oldest_cursor):
        return wire.Changes(reload=True, cursor=0, more=False, changes=[], **base)
    size, found = settings.changes_page, []
    for table in (Profile, Customer, TaxRate, PriceItem, Document, Capture, Message):
        rows: Any = table._default_manager.filter(change__gt=after, change__lte=state.counter)
        rows = rows.order_by("change")  # what is written meanwhile comes with the next question
        if table is Document:
            rows = rows.select_related("corrects")
        if after == 0:
            rows = rows.filter(removed_at=None)  # a new device needs no old removals
        found += rows[: size + 1]
    page = heapq.nsmallest(size, found, key=lambda row: row.change)
    more = len(found) > len(page)
    day = today(call)
    return wire.Changes(
        reload=False,
        cursor=(-page[-1].change if loading else page[-1].change) if more else state.counter,
        more=more,
        changes=[shapes.change(row, settings, day, own) for row in page],
        **base,
    )


# Requests from Claude


@at("GET", "/requests", wire.Requests)
def claude_requests(call: Call) -> BaseModel:
    """What Claude asked for: waiting requests first, then the newest."""
    rows = call.parts.actions.latest(call.tenant, call.parts.settings.list_results)
    return wire.Requests(requests=[shapes.request(row, call.who) for row in rows])


async def one_request(call: Call, request_id: UUID) -> BaseModel:
    row = await in_db(call.parts.actions.get, call.tenant, request_id)
    if row is None:
        raise Refused("not_found", "There is no such request.", 404)
    return shapes.request(row, call.who)


@at("POST", "/requests/{request_id}/approve", wire.RequestOut, wire.Decision)
async def approve_request(call: Call, body: wire.Decision, request_id: UUID) -> BaseModel:
    """Approve exactly one request (command `request`). It is done once."""
    prove(call, "request", str(request_id), body.approval)
    try:
        await call.parts.actions.approve(call.who.owner, request_id, body.approval.fingerprint)
    except NotPossible as reason:
        raise Refused("cannot_decide", str(reason)) from reason
    return await one_request(call, request_id)


@at("POST", "/requests/{request_id}/refuse", wire.RequestOut, wire.Refusal)
async def refuse_request(call: Call, body: wire.Refusal, request_id: UUID) -> BaseModel:
    """Refuse one request."""
    try:
        await in_db(call.parts.actions.refuse, call.who.owner, request_id, body.fingerprint)
    except NotPossible as reason:
        raise Refused("cannot_decide", str(reason)) from reason
    return await one_request(call, request_id)


@at("GET", "/activity", wire.ActivityPage, query=(("before", "Lines older than this id"),))
@inside
def activity(call: Call) -> BaseModel:
    """Everything that happened, newest first. Nobody can change this list."""
    size = call.parts.settings.list_results
    before = whole_number(call.query.get("before", ""), 2**62, 0, 2**62)
    rows = list(Activity.objects.filter(id__lt=before).order_by("-id")[: size + 1])
    return wire.ActivityPage(
        lines=[
            wire.ActivityLine(
                id=row.pk, at=row.at, who=row.get_actor_display(), what=row.action, outcome=row.outcome
            )
            for row in rows[:size]
        ],
        older=rows[size - 1].pk if len(rows) > size else None,
    )


# After a restore


def restore_state(call: Call) -> BaseModel:
    seen = restoring.overview(call.tenant)
    return wire.RestoreState(
        restored_counter=seen["restored_counter"],
        checks_open=seen["checks_open"],
        numbers=[wire.NumberState(**row) for row in seen["numbers"]],
        checks=[shapes.check(row) for row in seen["checks"]],
    )


@at("GET", "/restore", wire.RestoreState)
@inside
def get_restore(call: Call) -> BaseModel:
    """What the owner still has to confirm after a backup was restored."""
    records.profile_of(call.tenant, call.parts.settings)
    return restore_state(call)


@at("POST", "/restore/numbers", wire.RestoreState, wire.LastNumbers)
@inside
def restore_numbers(call: Call, body: wire.LastNumbers) -> BaseModel:
    """The last number of each kind that was really used. Until then nothing can be issued."""
    restoring.confirm_numbers(call.tenant, body.model_dump(), call.parts.settings)
    return restore_state(call)


@at("POST", "/restore/marks", wire.RestoreState, wire.LostMark)
@inside
def restore_mark(call: Call, body: wire.LostMark) -> BaseModel:
    """A mark this device holds and the server lost. It counts only after the owner says so."""
    restoring.claim_mark(call.tenant, body.document_id, body.mark)
    return restore_state(call)


@at("POST", "/restore/documents", wire.RestoreState, wire.LostDocument)
@inside
def restore_document(call: Call, body: wire.LostDocument) -> BaseModel:
    """An issued document this device holds and the server lost."""
    restoring.claim_document(call.tenant, body.model_dump(mode="json"), call.parts.settings)
    return restore_state(call)


@at("POST", "/restore/checks/{check_id}", wire.RestoreState, wire.Choice)
@inside
def restore_decide(call: Call, body: wire.Choice, check_id: UUID) -> BaseModel:
    """The owner's decision about one of them. Taking a document back is like issuing it: the owner sees all of it
    and signs its fingerprint (command `restore`, the target is the check's id)."""
    if body.apply and restoring.is_document(check_id):
        prove(call, "restore", str(check_id), body.approval)
    seen = body.approval.fingerprint if body.approval else None
    restoring.decide(call.tenant, call.who.owner.user_id, check_id, apply=body.apply, approved=seen)
    return restore_state(call)


@at("POST", "/restore/close", wire.RestoreState)
@inside
def restore_close(call: Call) -> BaseModel:
    """The owner is done checking."""
    restoring.close(call.tenant)
    return restore_state(call)
