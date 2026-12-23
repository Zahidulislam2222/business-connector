"""From a note to a quote draft, and what happens to its files.

The note is safe before anything else happens. The draft is a help: when AI is off, paused or fails, the note
stays and the owner writes the quote by hand.
"""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4, uuid5

from django.db.models import Q
from django.utils import timezone

from connector.clean import plain
from connector.data import SYNC_LOCK, business, in_db, one_at_a_time, record
from connector.settings import Settings
from paperwork.documents import DraftIn, save_draft, set_pdf, show
from paperwork.messages import ai_facts, put_ai_words
from paperwork.models import Customer, Document, Message, PriceItem
from paperwork.paper import make_pdf, paper_data
from paperwork.records import Refused, claim_id, profile_of, stamp

from .companies import MESSAGE_VERSION, QUOTE_VERSION, Speech, Writer, form
from .drafting import match_customer, price_list, question, read_form
from .files import NotThere, Store
from .gateway import CallFailed, Gateway, Paused
from .jobs import Later, Never, add_job
from .models import AiUse, Capture, File, Job

log = logging.getLogger("connector.intake")
State = Capture.State
DOCUMENT_OF_A_NOTE = UUID("5a3f5f0e-6c0e-4c56-9d5f-6f1f4d1c7f10")  # a fixed start for making ids


@dataclass
class CaptureIn:
    text: str
    recorded_at: datetime
    voice_id: UUID | None = None
    photo_ids: list[UUID] = field(default_factory=list)
    customer_id: UUID | None = None
    wants_draft: bool = True


def missing_files(capture: Capture) -> list[UUID]:
    wanted = [*([capture.voice_id] if capture.voice_id else []), *capture.photo_ids]
    there = set(File.objects.filter(pk__in=wanted, gone_at=None).values_list("pk", flat=True))
    return [file_id for file_id in wanted if file_id not in there]


def save_capture(tenant: UUID, capture_id: UUID, wanted: CaptureIn, settings: Settings) -> Capture:
    """Store the note. It can come before or after its files; the work starts when all of them are there."""
    if len(wanted.photo_ids) > settings.photos_per_note:
        raise Refused("too_many_photos", f"A note holds up to {settings.photos_per_note} photos.", 422)
    if not wanted.text.strip() and wanted.voice_id is None and not wanted.photo_ids:
        raise Refused("empty_note", "The note is empty.", 422)
    if wanted.customer_id and not Customer.objects.filter(pk=wanted.customer_id).exists():
        raise Refused("unknown_customer", "This customer does not exist.", 422)
    kinds = dict(File.objects.filter(pk__in=[wanted.voice_id, *wanted.photo_ids]).values_list("pk", "kind"))
    if (wanted.voice_id and kinds.get(wanted.voice_id, "voice") != "voice") or any(
        kinds.get(photo, "photo") != "photo" for photo in wanted.photo_ids
    ):
        raise Refused("wrong_type", "A file of this note is of another kind.", 422)
    capture = claim_id(Capture, tenant, capture_id)
    if capture is not None:
        if capture.removed_at is not None:
            raise Refused("removed_elsewhere", "This note was removed on another device.", 410)
        # A note is not edited. The same note again is a repeat, and a chance to go on when files came late.
        start_if_whole(tenant, capture)
        return capture
    capture = Capture(id=capture_id, tenant_id=tenant, change=0, state=State.UPLOADING, **asdict(wanted))
    stamp(capture, tenant)
    capture.save(force_insert=True)
    record(tenant, "owner", "Saved a job note", "done", {"note": str(capture_id)})
    start_if_whole(tenant, capture)
    return capture


def start_if_whole(tenant: UUID, capture: Capture) -> None:
    if capture.state != State.UPLOADING or missing_files(capture):
        return
    if not capture.wants_draft or not (capture.text.strip() or capture.voice_id):
        put_state(tenant, capture, State.KEPT)
        return
    put_state(tenant, capture, State.WORKING)
    add_job(tenant, "capture", capture.pk)


def file_arrived(tenant: UUID, file_id: UUID) -> None:
    one_at_a_time(tenant, SYNC_LOCK)  # before reading, or a removal at the same moment would be undone
    rows = Capture.objects.filter(state=State.UPLOADING, removed_at=None)
    for capture in rows.filter(Q(voice_id=file_id) | Q(photo_ids__contains=[file_id])):
        start_if_whole(tenant, capture)


def put_state(tenant: UUID, capture: Capture, state: str, problem: str = "") -> None:
    capture.state, capture.problem = state, problem
    capture.version += 1
    stamp(capture, tenant)
    capture.save()


def try_again(tenant: UUID, capture_id: UUID) -> Capture:
    """The owner taps "try again", for example after AI was switched on."""
    capture = claim_id(Capture, tenant, capture_id)
    if capture is None or capture.removed_at is not None:
        raise Refused("not_found", "This does not exist.", 404)
    if capture.words_gone_at is not None:
        raise Refused("words_gone", "The voice of this note was deleted after its time.")
    if capture.state in (State.PAUSED, State.FAILED, State.KEPT) and (capture.text.strip() or capture.voice_id):
        capture.wants_draft = True
        put_state(tenant, capture, State.WORKING)
        add_job(tenant, "capture", capture.pk)
    return capture


def stop(tenant: UUID, capture_id: UUID) -> Capture:
    """Stop a running draft. A result that still arrives is dropped."""
    capture = claim_id(Capture, tenant, capture_id)
    if capture is None:
        raise Refused("not_found", "This does not exist.", 404)
    if capture.state in (State.WORKING, State.UPLOADING):
        put_state(tenant, capture, State.KEPT)
    return capture


def said_wrong(tenant: UUID, document_id: UUID) -> None:
    """ "This draft was wrong": counted for the day, without any content."""
    document = Document.objects.filter(pk=document_id).first()
    if document is None or document.made_by != "ai":
        raise Refused("not_an_ai_draft", "This was not made by AI.", 422)
    today = timezone.now().date()
    AiUse.objects.bulk_create([AiUse(tenant_id=tenant, day=today)], ignore_conflicts=True)
    use = AiUse.objects.select_for_update().get(day=today)
    use.wrong += 1
    use.save()
    record(tenant, "owner", "Said that an AI draft was wrong", "done", {"document": str(document_id)})


# Files of a note and when they go


def forget_file(tenant: UUID, row: File) -> None:
    """The row says it is gone at once; the job removes the content from the disk."""
    if row.gone_at is None:
        row.gone_at = timezone.now()
        row.save(update_fields=["gone_at"])
        add_job(tenant, "forget", row.pk, row.stored_as)


def remove_photo(tenant: UUID, file_id: UUID) -> None:
    one_at_a_time(tenant, SYNC_LOCK)
    row = File.objects.select_for_update().filter(pk=file_id, kind="photo").first()
    if row is None:
        raise Refused("not_found", "This does not exist.", 404)
    for capture in Capture.objects.filter(photo_ids__contains=[file_id]):
        capture.photo_ids = [photo for photo in capture.photo_ids if photo != file_id]
        put_state(tenant, capture, capture.state, capture.problem)
        start_if_whole(tenant, capture)
    if row.gone_at is None:
        forget_file(tenant, row)
        add_job(tenant, "log", file_id, "file")
        record(tenant, "owner", "Removed a photo", "done")


def remove_capture(tenant: UUID, capture_id: UUID) -> None:
    from paperwork.records import remove

    capture = claim_id(Capture, tenant, capture_id)
    if capture is None:
        raise Refused("not_found", "This does not exist.", 404)
    if capture.removed_at is not None:
        return
    for row in File.objects.filter(pk__in=[capture.voice_id, *capture.photo_ids]):
        forget_file(tenant, row)
    capture.text = capture.heard = ""
    Document.objects.filter(capture_id=capture_id, state="draft").update(heard=None, suggestion=None)
    remove(capture, tenant)
    record(tenant, "owner", "Removed a job note", "done", {"note": str(capture_id)})


# The work itself


class Intake:
    """What the job loop runs for notes, messages and PDFs."""

    def __init__(self, store: Store, gateway: Gateway, speech: Speech, writer: Writer, settings: Settings) -> None:
        self.store, self.gateway, self._speech, self._writer = store, gateway, speech, writer
        self._settings = settings

    def _load(self, tenant: UUID, capture_id: UUID) -> tuple[Capture, File | None, list[File]] | None:
        with business(tenant):
            capture = Capture.objects.filter(pk=capture_id, removed_at=None, state=State.WORKING).first()
            if capture is None:
                return None
            voice = File.objects.filter(pk=capture.voice_id, gone_at=None).first() if capture.voice_id else None
            use_photos = capture.photo_ids if self._settings.draft_photos else []
            return capture, voice, list(File.objects.filter(pk__in=use_photos, gone_at=None))

    def _open(self, tenant: UUID, row: File) -> bytes:
        try:
            return self.store.whole(tenant, row.pk, row.stored_as, bytes(row.key_sealed))
        except NotThere as problem:
            raise Never("file_missing") from problem

    def _names(self, tenant: UUID) -> list[str]:
        """The words of the price list help the speech service with the names of parts."""
        with business(tenant):
            rows = PriceItem.objects.filter(removed_at=None).order_by("-updated_at")
            return [name[:50] for name in rows.values_list("name", flat=True)[:100]]

    def _keep_heard(self, tenant: UUID, capture_id: UUID, heard: str) -> None:
        with business(tenant):
            capture = claim_id(Capture, tenant, capture_id)
            if capture is not None and capture.removed_at is None:
                capture.heard = heard
                put_state(tenant, capture, capture.state)

    async def capture(self, job: Job) -> None:
        """Two paid steps. A repeated job does not repeat a step that is already done."""
        tenant, loaded = job.tenant_id, await in_db(self._load, job.tenant_id, job.target)
        if loaded is None:
            return  # removed or stopped meanwhile
        capture, voice, photos = loaded
        try:
            heard = capture.heard
            if voice is not None and not heard:
                sound = await in_db(self._open, tenant, voice)
                seconds, names = voice.seconds or 0, await in_db(self._names, tenant)
                heard = await self.gateway.call(
                    tenant,
                    "speech",
                    self._speech.worst(max(seconds, voice.size // (self._settings.voice_kbit_least * 125))),
                    lambda: self._speech.hear(sound, seconds, names),
                    seconds=seconds,
                )
                heard = plain(heard, self._settings.heard_max_characters)
                await in_db(self._keep_heard, tenant, job.target, heard)
            note = "\n".join(filter(None, [capture.text.strip(), heard.strip()]))
            if not note:
                raise Never("nothing_heard")
            items, asked = await in_db(self._question, tenant, note)
            pictures = [await in_db(self._open, tenant, photo) for photo in photos]
            wanted = form(QUOTE_VERSION)
            raw = await self.gateway.call(
                tenant,
                "writer",
                self._writer.worst(wanted, asked, pictures),
                lambda: self._writer.fill(wanted, asked, pictures),
            )
            await in_db(self._make_draft, tenant, job.target, raw, items, note)
        except Paused as reason:
            await in_db(self._set, tenant, job.target, State.PAUSED, str(reason))
        except CallFailed as reason:
            if reason.again:
                raise Later(str(reason)) from reason
            raise Never(str(reason)) from reason

    def _question(self, tenant: UUID, note: str) -> tuple[dict[str, PriceItem], str]:
        with business(tenant):
            items = price_list()
            return items, question(items, note)

    def _set(self, tenant: UUID, capture_id: UUID, state: str, problem: str) -> None:
        with business(tenant):
            capture = claim_id(Capture, tenant, capture_id)
            if capture is not None and capture.state == State.WORKING:
                put_state(tenant, capture, state, problem)
                record(tenant, "ai", "Tried to draft a quote", "failed", {"note": str(capture_id)})

    async def capture_gave_up(self, job: Job, problem: str) -> None:
        await in_db(self._set, job.tenant_id, job.target, State.FAILED, problem[:40])

    def _make_draft(
        self, tenant: UUID, capture_id: UUID, raw: dict[str, Any], items: dict[str, PriceItem], note: str
    ) -> None:
        with business(tenant):
            capture = claim_id(Capture, tenant, capture_id)
            if capture is None or capture.removed_at is not None or capture.state != State.WORKING:
                return
            about, said_customer, lines, shown = read_form(raw, items, self._settings)
            heard = {**shown, "text": note, "customer": said_customer, "version": QUOTE_VERSION}
            by_hand = Document.objects.filter(capture_id=capture_id, removed_at=None).first()
            if by_hand is not None:
                # The owner was faster. The result becomes a suggestion on that draft, never a second one.
                if by_hand.state == Document.State.DRAFT:
                    names = {str(line.id): line for line in lines}
                    for row in heard["lines"]:
                        line = names[row["line"]]
                        row |= {
                            "name": line.name,
                            "unit": line.unit,
                            "quantity": f"{line.quantity.normalize():f}",
                            "item_id": str(line.item_id) if line.item_id else None,
                            "tax_rate_id": str(line.tax_rate_id) if line.tax_rate_id else None,
                        }
                    by_hand.suggestion = {**heard, "about": about}
                    by_hand.version += 1
                    stamp(by_hand, tenant)
                    by_hand.save()
                document = by_hand
            else:
                profile = profile_of(tenant, self._settings)
                draft = DraftIn(
                    kind="quote",
                    customer_id=capture.customer_id or match_customer(said_customer),
                    about=about,
                    notes="",
                    days=profile.quote_valid_days,
                    supply_on=None,
                    lines=lines,
                    capture_id=capture_id,
                )
                # The same note always makes the same id, unless its first draft was removed.
                new_id = uuid5(DOCUMENT_OF_A_NOTE, f"{tenant}:{capture_id}")
                if Document.objects.filter(pk=new_id).exists():
                    new_id = uuid4()
                document = save_draft(tenant, new_id, 0, draft, self._settings, maker="ai")
                document.heard = heard
                document.save(update_fields=["heard"])
            capture.document_id = document.pk
            put_state(tenant, capture, State.DRAFTED)
            today = timezone.now().date()
            use = AiUse.objects.filter(day=today).first()
            if use:
                AiUse.objects.filter(pk=use.pk).update(drafts=use.drafts + 1)

    # Messages

    def _message_facts(self, tenant: UUID, message_id: UUID) -> str | None:
        with business(tenant):
            message = Message.objects.select_related("document").filter(pk=message_id, state="writing").first()
            return ai_facts(message.document, message, profile_of(tenant, self._settings)) if message else None

    def _put_words(self, tenant: UUID, message_id: UUID, words: str | None) -> None:
        with business(tenant):
            put_ai_words(tenant, message_id, words, self._settings)

    async def message(self, job: Job) -> None:
        asked = await in_db(self._message_facts, job.tenant_id, job.target)
        if asked is None:
            return
        wanted, words = form(MESSAGE_VERSION), None
        try:
            raw = await self.gateway.call(
                job.tenant_id,
                "writer",
                self._writer.worst(wanted, asked, []),
                lambda: self._writer.fill(wanted, asked, []),
            )
            words = raw["message"] if isinstance(raw.get("message"), str) else None
        except (Paused, CallFailed) as reason:
            # The owner waits for these few words, so there is no second round: the template is used.
            log.info("message draft falls back to the template: %s", reason)
        await in_db(self._put_words, job.tenant_id, job.target, words)

    async def message_gave_up(self, job: Job, problem: str) -> None:
        await in_db(self._put_words, job.tenant_id, job.target, None)

    # PDFs

    def _pdf(self, tenant: UUID, document_id: UUID) -> None:
        with business(tenant):
            document = Document.objects.select_related("corrects").filter(pk=document_id).first()
            if document is None or document.state == Document.State.DRAFT:
                return
            old = File.objects.filter(pk=document.pdf_id, gone_at=None).first() if document.pdf_id else None
            if old is not None and self.store.exists(old.stored_as):
                return
            shown = show(document, self._settings)
            data = paper_data(document, shown.lines, shown.totals)
        content = make_pdf(data)  # outside the transaction: it can take a while
        file_id = uuid4()
        stored = self.store.keep(tenant, file_id, content)
        with business(tenant):
            File.objects.create(
                id=file_id, tenant_id=tenant, kind="pdf", media_type="application/pdf", **asdict(stored)
            )
            set_pdf(tenant, document_id, file_id)

    async def pdf(self, job: Job) -> None:
        await in_db(self._pdf, job.tenant_id, job.target)

    async def forget(self, job: Job) -> None:
        await in_db(self.store.delete, job.word)


# Clean-up, one business at a time


def tidy_business(tenant: UUID, settings: Settings) -> None:
    now = timezone.now()
    with business(tenant):
        one_at_a_time(tenant, SYNC_LOCK)  # before reading: a note that is removed meanwhile must stay removed
        after_draft = now - timedelta(days=settings.voice_days_after_draft)
        oldest = now - timedelta(days=settings.voice_days_max)
        closed = Document.objects.filter(
            Q(issued_at__lt=after_draft) | Q(removed_at__lt=after_draft), capture_id__isnull=False
        ).values("capture_id")
        due = Capture.objects.filter(words_gone_at=None, removed_at=None).filter(
            # Since it arrived, not since the phone says it was recorded: a phone clock can be years off.
            Q(created_at__lt=oldest) | Q(pk__in=closed)
        )
        for capture in due[:500]:
            for row in File.objects.filter(pk__in=[capture.voice_id], gone_at=None):
                forget_file(tenant, row)
            capture.heard, capture.words_gone_at = "", now
            put_state(tenant, capture, capture.state, capture.problem)
            Document.objects.filter(capture_id=capture.pk, state="draft").update(heard=None, suggestion=None)
        for row in File.objects.filter(delete_after__lt=now, gone_at=None)[:500]:
            forget_file(tenant, row)
        orphans = now - timedelta(days=settings.orphan_file_days)
        used = set()
        for voice, photos in Capture.objects.values_list("voice_id", "photo_ids"):
            used |= {voice, *photos}
        for row in File.objects.filter(kind__in=["voice", "photo"], created_at__lt=orphans, gone_at=None):
            if row.pk not in used:
                forget_file(tenant, row)
        File.objects.filter(gone_at__lt=now - timedelta(days=settings.purge_removed_days)).delete()


def tidy_files(tenants: list[UUID], store: Store, settings: Settings) -> int:
    """Content without a row: a crash between the two, or a restore. It waits, because a device may send its
    note again, and is then removed."""
    known: set[str] = set()
    for tenant in tenants:
        with business(tenant):
            known |= set(File.objects.filter(gone_at=None).values_list("stored_as", flat=True))
    oldest = timezone.now().timestamp() - settings.orphan_file_days * 86400
    lost = [name for name, made in store.names() if name not in known and made < oldest]
    for name in lost:
        store.delete(name)
    return len(lost)
