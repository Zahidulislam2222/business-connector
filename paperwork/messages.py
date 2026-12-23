"""Words for a customer. They are only drafted here; the owner sends them from their own phone or PC."""

from __future__ import annotations

import re
from datetime import date
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from django.utils import timezone

from connector.clean import plain
from connector.data import record
from connector.settings import Settings

from .documents import lines_of, locked, move, ref
from .models import Document, Message, Profile
from .records import Refused, claim_id, profile_of, stamp
from .totals import written

Purpose = Message.Purpose
TEMPLATES = {
    Purpose.SEND_QUOTE: (
        "Hello {customer}, here is quote {number} for {about}. The total is {total}. It is valid until {until}. "
        "Let me know if you would like to go ahead."
    ),
    Purpose.SEND_INVOICE: (
        "Hello {customer}, here is invoice {number} for {about}. The total is {total}, due by {until}. Thank you."
    ),
    Purpose.CHASE_QUOTE: (
        "Hello {customer}, I sent you quote {number} for {about}. It is valid until {until}. "
        "Do you have any questions, or would you like to go ahead?"
    ),
    Purpose.CHASE_INVOICE: (
        "Hello {customer}, invoice {number} for {total} was due on {until}. "
        "If you have already paid, thank you. If not, could you please take care of it?"
    ),
}
PLACES = ("customer", "number", "about", "total", "until")
FITS = {
    Purpose.SEND_QUOTE: "quote",
    Purpose.CHASE_QUOTE: "quote",
    Purpose.SEND_INVOICE: "invoice",
    Purpose.CHASE_INVOICE: "invoice",
}
# Anything that a phone could turn into a link: letters after a dot without a space, "//", "www", or a dot before
# a path. A sentence without a space after its full stop is caught too; then the template is used.
DOT = r"[.\u3002\uff0e\uff61]"
WEB = re.compile(rf"(?i)//|\bwww\b|\w{DOT}(?=[^\W\d_])|\w\s?{DOT}\s?[^\W\d_]{{2,}}\s?/")
NUMBER = re.compile(r"\d[\d.,/-]*\d|\d")
LONG_NUMBER = re.compile(r"(?:\d[\s().-]*){7,}")


def day_words(day: date | None) -> str:
    return f"{day.day} {day:%B %Y}" if day else ""


def facts(document: Document) -> dict[str, str]:
    customer = document.customer_copy or {}
    return {
        "customer": str(customer.get("name", "")),
        "number": document.number or "",
        "about": document.about or "the work",
        "total": written(document.total, document.currency),
        "until": day_words(document.due_on),
    }


def fill(template: str, values: dict[str, str]) -> str:
    """Only the five known places are filled. Anything else in braces stays as it was typed."""
    return re.sub(r"\{(\w+)\}", lambda found: values.get(found[1], found[0]), template)


def with_sign_off(text: str, profile: Profile) -> str:
    return f"{text.strip()}\n\n{profile.sign_off.strip()}" if profile.sign_off.strip() else text.strip()


def from_template(document: Document, purpose: str, profile: Profile) -> str:
    template = str(profile.messages.get(purpose) or TEMPLATES[Purpose(purpose)])
    return with_sign_off(fill(template, facts(document)), profile)


def check_ai_words(text: str, document: Document, business: str, limit: int) -> str:
    """The text when it is safe to show, otherwise an empty text and the template is used.

    No web address, no email address, no phone number, and no number that is not one of the document's own.
    """
    text = plain(text, limit * 2)
    if not text or len(text) > limit or "@" in text or WEB.search(text):
        return ""
    known = facts(document)
    allowed = set(NUMBER.findall(" ".join([*known.values(), business])))
    for day in (document.issued_on, document.due_on):
        if day:
            allowed |= {str(day.day), str(day.year)}
    left = text
    for value in sorted(filter(None, [*known.values(), business]), key=len, reverse=True):
        left = left.replace(value, " ")
    if LONG_NUMBER.search(left):
        return ""
    return text if all(found.rstrip(".,/-") in allowed for found in NUMBER.findall(left)) else ""


def ai_facts(document: Document, message: Message, profile: Profile) -> str:
    known = facts(document)
    names = {"customer": "Customer", "number": "Number", "about": "For", "total": "Total"}
    rows = [f"{label}: {known[key]}" for key, label in names.items()]
    rows.append(f"{'Valid until' if document.kind == 'quote' else 'Due'}: {known['until']}")
    purpose = Purpose(message.purpose).label
    business = profile.trading_name or profile.legal_name
    return "\n".join([f"Purpose: {purpose}", f"Tone: {message.tone}", f"Business: {business}", *rows])


def write(
    tenant: UUID,
    document_id: UUID,
    message_id: UUID,
    purpose: str,
    settings: Settings,
    *,
    by_ai: bool,
    tone: str = "friendly",
) -> Message:
    from intake.jobs import add_job

    document = locked(tenant, document_id)
    again = claim_id(Message, tenant, message_id)
    if again is not None:
        if again.document_id == document_id and again.purpose == purpose:
            return again
        raise Refused("id_taken", "This id was already used.")
    if FITS[Purpose(purpose)] != document.kind:
        raise Refused("wrong_purpose", "This message does not fit this document.", 422)
    if document.state == Document.State.DRAFT:
        raise Refused("not_issued", "Issue the document first.")
    profile = profile_of(tenant, settings)
    message = Message(
        id=message_id,
        tenant_id=tenant,
        change=0,
        document=document,
        purpose=purpose,
        tone=tone,
        text=from_template(document, purpose, profile),
        state=Message.State.WRITING if by_ai else Message.State.READY,
    )
    stamp(message, tenant)
    message.save(force_insert=True)
    if by_ai:
        add_job(tenant, "message", message.pk)
    record(tenant, "owner", "Asked for a message draft", "done", ref(document))
    return message


def put_ai_words(tenant: UUID, message_id: UUID, words: str | None, settings: Settings) -> None:
    """Called when the AI is done, or with None when it gave up. The template is always there to fall back on."""
    message = claim_id(Message, tenant, message_id)
    if message is None or message.state != Message.State.WRITING:
        return
    profile, document = profile_of(tenant, settings), message.document
    business = profile.trading_name or profile.legal_name
    good = check_ai_words(words or "", document, business, settings.message_max_characters)
    if good:
        message.text, message.made_by = with_sign_off(good, profile), "ai"
    message.state = Message.State.READY
    message.version += 1
    stamp(message, tenant)
    message.save()
    record(tenant, "ai", "Wrote a message draft", "done" if good else "failed", ref(document))


def shared(tenant: UUID, message_id: UUID, zone: ZoneInfo) -> Message:
    """The owner said that they sent it. This service cannot check that."""
    message = claim_id(Message, tenant, message_id)
    if message is None:
        raise Refused("not_found", "This does not exist.", 404)
    if message.state == Message.State.SHARED:
        return message
    document = locked(tenant, message.document_id)
    message.state = Message.State.SHARED
    message.version += 1
    stamp(message, tenant)
    message.save()
    document.chased_on = timezone.now().astimezone(zone).date()
    move(tenant, document, document.state)
    record(tenant, "owner", f"Shared a message about {document.number}", "done", ref(document))
    return message


def lines_words(document: Document) -> list[dict[str, Any]]:
    """The lines in plain words, for Claude and for the export."""
    return [
        {
            "name": line.name,
            "quantity": f"{line.quantity.normalize():f} {line.unit}".strip(),
            "price": written(line.price, document.currency) if line.price is not None else "needs a price",
            "net": written(line.net, document.currency) if line.net is not None else None,
        }
        for line in lines_of(document)
    ]
