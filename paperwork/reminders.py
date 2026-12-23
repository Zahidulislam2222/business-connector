"""What waits for an answer and what is late. Worked out from the documents; nothing is sent from here."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from django.utils import timezone

from connector.settings import Settings

from .models import Document
from .records import profile_of


@dataclass(frozen=True)
class Reminder:
    document: Document
    kind: str  # quote_unanswered or invoice_late
    days: int  # since it was issued, or since it was due


def today_in(zone: ZoneInfo) -> date:
    return timezone.now().astimezone(zone).date()


def is_expired(document: Document, today: date) -> bool:
    return (
        document.kind == "quote" and document.state == "issued" and document.due_on is not None
        and document.due_on < today
    )  # fmt: skip


def reminders(tenant: UUID, zone: ZoneInfo, settings: Settings) -> list[Reminder]:
    """Quotes without an answer and invoices past their date. After the owner wrote to the customer, a reminder
    rests for the same number of days."""
    profile, today = profile_of(tenant, settings), today_in(zone)
    found: list[Reminder] = []
    rows = Document.objects.filter(state="issued", kind__in=["quote", "invoice"], removed_at=None)
    for row in rows.order_by("due_on")[:1000]:
        if row.kind == "quote":
            wait, start = profile.remind_quote_days, row.issued_on
            if is_expired(row, today):
                continue
        else:
            wait, start = profile.remind_invoice_days, row.due_on
        if wait <= 0 or start is None:
            continue
        rests = row.chased_on is not None and today < row.chased_on + timedelta(days=wait)
        if today >= start + timedelta(days=wait) and not rests:
            kind = "quote_unanswered" if row.kind == "quote" else "invoice_late"
            found.append(Reminder(row, kind, (today - start).days))
    return found
