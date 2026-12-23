"""What Claude may read of the business's own records, and what an approved request of Claude does with them.

No function here issues, sends, marks, deletes or changes a price.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import UUID, uuid5
from zoneinfo import ZoneInfo

from django.db.models import Q

from connector.data import business, record
from connector.settings import Settings

from .documents import DraftIn, LineIn, save_draft
from .messages import lines_words
from .models import Customer, Document, PriceItem, Profile
from .records import Refused, claim_id, profile_of, save_simple, sync_state
from .reminders import is_expired, reminders, today_in
from .totals import written

MADE_FROM = UUID("c3a2f7de-3f0d-4a53-9f0f-0f3f6a7b1d20")  # a fixed start for ids made from a request's id
RESTORED = "A backup was restored lately and marks such as 'paid' may be missing. Tell the owner to check."


def uses_own_list(tenant: UUID) -> bool:
    with business(tenant):
        profile = Profile.objects.filter(tenant_id=tenant).first()
        return profile is not None and profile.customer_source == "own"


def shown_customer(row: Customer) -> dict[str, Any]:
    names = ("name", "company", "email", "phone", "address")
    return {"customer_id": str(row.pk), **{name: getattr(row, name) for name in names}}


def find_customers(tenant: UUID, words: str, limit: int) -> tuple[list[dict[str, Any]], int]:
    with business(tenant):
        rows = Customer.objects.filter(removed_at=None)
        for word in words.split()[:8]:
            fits = Q(name__icontains=word) | Q(company__icontains=word)
            rows = rows.filter(fits | Q(email__icontains=word) | Q(phone__icontains=word))
        return [shown_customer(row) for row in rows.order_by("name", "pk")[:limit]], rows.count()


def get_customer(tenant: UUID, customer_id: UUID) -> tuple[dict[str, Any], str] | None:
    with business(tenant):
        row = Customer.objects.filter(pk=customer_id, removed_at=None).first()
        return (shown_customer(row), row.notes) if row else None


def email_known(tenant: UUID, email: str) -> bool:
    with business(tenant):
        return Customer.objects.filter(email__iexact=email, removed_at=None).exists()


def prices(tenant: UUID, words: str, limit: int) -> tuple[list[dict[str, Any]], int]:
    with business(tenant):
        currency = Profile.objects.filter(tenant_id=tenant).values_list("currency", flat=True).first() or "GBP"
        rows = PriceItem.objects.filter(removed_at=None).select_related("tax_rate")
        for word in words.split()[:8]:
            rows = rows.filter(Q(name__icontains=word) | Q(also_called__icontains=word))
        found = [
            {
                "item_id": str(row.pk),
                "name": row.name,
                "unit": row.unit,
                "price": written(row.price, currency),
                "tax": f"{row.tax_rate.name} {row.tax_rate.percent.normalize():f}%" if row.tax_rate else "none",
            }
            for row in rows.order_by("name", "pk")[:limit]
        ]
        return found, rows.count()


def shown_document(row: Document, zone: ZoneInfo, settings: Settings) -> dict[str, Any]:
    customer = row.customer_copy or {}
    if row.state == "draft" and row.customer_id:
        found = Customer.objects.filter(pk=row.customer_id).values_list("name", flat=True).first()
        customer = {"name": found or ""}
    last = {"quote": "valid_until", "invoice": "due"}.get(row.kind, "due")
    return {
        "document_id": str(row.pk),
        "number": row.number or "draft",
        "state": "expired" if is_expired(row, today_in(zone)) else row.get_state_display().lower(),
        "customer": customer.get("name", ""),
        "about": row.about,
        "total": written(row.total, row.currency),
        "date": row.issued_on.isoformat() if row.issued_on else None,
        last: row.due_on.isoformat() if row.due_on else None,
        "page": f"{settings.public_url}/documents/{row.pk}",
    }


def list_documents(
    tenant: UUID, kind: str, which: str, zone: ZoneInfo, settings: Settings
) -> tuple[list[dict[str, Any]], int, bool]:
    states = {
        "open": ["issued"],
        "drafts": ["draft"],
        "unpaid": ["issued"],
        "all": list(Document.State.values),
    }
    with business(tenant):
        rows = Document.objects.filter(kind=kind, state__in=states[which], removed_at=None)
        shown = [
            shown_document(row, zone, settings) for row in rows.order_by("-created_at")[: settings.list_results]
        ]
        return shown, rows.count(), sync_state(tenant).checks_open


def get_document(tenant: UUID, document_id: UUID, zone: ZoneInfo, settings: Settings) -> dict[str, Any] | None:
    with business(tenant):
        row = Document.objects.filter(pk=document_id, removed_at=None).first()
        return shown_document(row, zone, settings) | {"lines": lines_words(row)} if row else None


def follow_ups(tenant: UUID, zone: ZoneInfo, settings: Settings) -> tuple[list[dict[str, Any]], bool]:
    words = {"quote_unanswered": "no answer yet", "invoice_late": "not paid, past its date"}
    with business(tenant):
        found = reminders(tenant, zone, settings)[: settings.list_results]
        shown = [
            shown_document(r.document, zone, settings) | {"why": words[r.kind], "days": r.days} for r in found
        ]
        return shown, sync_state(tenant).checks_open


# What an approved request does


def add_customer(tenant: UUID, action_id: UUID, payload: dict[str, Any], settings: Settings) -> str:
    """The id comes from the request, so doing it twice gives one customer."""
    new_id = uuid5(MADE_FROM, str(action_id))
    with business(tenant):
        if claim_id(Customer, tenant, new_id) is not None:
            return str(new_id)
        if Customer.objects.filter(email__iexact=payload["email"], removed_at=None).exists():
            raise Refused("already_there", "A customer with this email already exists. Nothing was added.")
        name = f"{payload['first_name']} {payload['last_name']}".strip()[:120]
        values = {"name": name, "email": payload["email"], "phone": payload["phone"]}
        save_simple(Customer, tenant, new_id, 0, values, settings)
    return str(new_id)


def make_quote(tenant: UUID, action_id: UUID, payload: dict[str, Any], settings: Settings) -> str:
    """A draft marked as asked for by Claude. Prices come from the price list as it is now."""
    new_id = uuid5(MADE_FROM, str(action_id))
    with business(tenant):
        if claim_id(Document, tenant, new_id) is not None:
            return str(new_id)
        lines = []
        for position, line in enumerate(payload["lines"]):
            item = (
                PriceItem.objects.filter(pk=line["item_id"], removed_at=None).first() if line["item_id"] else None
            )
            if line["item_id"] and item is None:
                raise Refused("unknown_item", f"{line['name']} is no longer in the price list. Nothing was made.")
            lines.append(
                LineIn(
                    id=uuid5(new_id, str(position)),
                    name=item.name if item else line["name"],
                    unit=item.unit if item else "",
                    quantity=Decimal(line["quantity"]),
                    price_from="list" if item else "none",
                    item_id=item.pk if item else None,
                    tax_rate_id=item.tax_rate_id if item else None,
                )
            )
        draft = DraftIn(
            kind="quote",
            customer_id=customer_of_request(tenant, action_id, payload, settings),
            about=payload["about"],
            notes="",
            days=profile_of(tenant, settings).quote_valid_days,
            supply_on=None,
            lines=lines,
        )
        save_draft(tenant, new_id, 0, draft, settings, maker="claude")
    return str(new_id)


def customer_of_request(tenant: UUID, action_id: UUID, payload: dict[str, Any], settings: Settings) -> UUID:
    """A customer from HubSpot gets a copy here once, because a document needs a name and an address."""
    given = payload["customer_id"]
    if not given.isdigit():
        if not Customer.objects.filter(pk=given, removed_at=None).exists():
            raise Refused("unknown_customer", "This customer no longer exists. Nothing was made.")
        return UUID(given)
    known = Customer.objects.filter(hubspot_id=given, removed_at=None).first()
    if known is not None:
        return known.pk
    new_id = uuid5(MADE_FROM, f"{action_id}:customer")
    # HubSpot allows longer texts than our own list.
    values = {
        "name": payload["customer_name"][:120],
        "email": payload["customer_email"][:254],
        "phone": payload["customer_phone"][:40],
        "hubspot_id": given,
    }
    save_simple(Customer, tenant, new_id, 0, values, settings)
    record(tenant, "system", "Copied a customer from HubSpot", "done", {"record": str(new_id)})
    return new_id


def already_made(tenant: UUID, action_id: UUID, kind: str) -> str | None:
    table: Any = Document if kind == "quote_draft" else Customer
    new_id = uuid5(MADE_FROM, str(action_id))
    with business(tenant):
        return str(new_id) if table.objects.filter(pk=new_id).exists() else None
