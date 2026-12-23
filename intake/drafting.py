"""From a filled form to a quote draft. Code, not the model, looks up items, prices and tax and checks the form."""

from __future__ import annotations

import re
import unicodedata
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, ValidationError

from connector.clean import one_line
from connector.settings import Settings
from paperwork.documents import LineIn
from paperwork.models import Customer, PriceItem

from .gateway import CallFailed

QUANTITY_MAX = Decimal(100_000)
DOUBTS_MAX = 12


class FormLine(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    item: str
    name: str
    quantity: str
    said: str
    unsure: bool


class QuoteForm(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    about: str
    customer: str
    lines: list[FormLine]
    doubts: list[str]


def price_list() -> dict[str, PriceItem]:
    rows = PriceItem.objects.filter(removed_at=None).order_by("name", "pk")
    return {f"p{number}": row for number, row in enumerate(rows, 1)}


def question(items: dict[str, PriceItem], note: str) -> str:
    """What the model gets: references, names and units, and the note. No prices, no customers."""
    listed = "\n".join(
        f"{key} | {one_line(item.name, 120)} | {one_line(item.unit, 20)}"
        + (f" | also called: {one_line(item.also_called, 300)}" if item.also_called else "")
        for key, item in items.items()
    )
    return (
        f"<price_list>\nreference | name | unit\n{listed or '(empty)'}\n</price_list>\n\n"
        f"<note>\n{fenced(note)}\n</note>"
    )


def fenced(text: str) -> str:
    """The note cannot close its own fence."""
    return text.replace("<", "(").replace(">", ")")


def quantity_of(text: str) -> Decimal | None:
    try:
        value = Decimal(text.strip().replace(",", "."))
        value = value.quantize(Decimal("0.001"))
    except InvalidOperation:
        return None
    return value if 0 < value <= QUANTITY_MAX else None


def read_form(raw: dict[str, Any], items: dict[str, PriceItem], settings: Settings) -> tuple[Any, ...]:
    """(about, customer words, lines, what to show the owner about them). Raises when the form is not usable."""
    try:
        filled = QuoteForm.model_validate(raw)
    except ValidationError as problem:
        raise CallFailed("writer_wrong_form") from problem
    doubts = [one_line(text, 300) for text in filled.doubts if one_line(text, 300)][:DOUBTS_MAX]
    lines: list[LineIn] = []
    seen: list[dict[str, Any]] = []
    for line in filled.lines[: settings.document_lines_max]:
        item = items.get(line.item.strip())
        quantity, unsure = quantity_of(line.quantity), line.unsure
        if line.item.strip() and item is None:
            unsure = True
        if quantity is None:
            quantity, unsure = Decimal(1), True
        name = item.name if item else one_line(line.name, 300)
        if not name:
            continue
        lines.append(
            LineIn(
                id=uuid4(),
                name=name,
                unit=item.unit if item else "",
                quantity=quantity,
                price_from="list" if item else "none",
                item_id=item.pk if item else None,
                tax_rate_id=item.tax_rate_id if item else None,
            )
        )
        seen.append(
            {
                "line": str(lines[-1].id),
                "said": one_line(line.said, 300),
                "matched": item is not None,
                "unsure": unsure,
            }
        )
    if len(filled.lines) > settings.document_lines_max:
        doubts.append("The note had more lines than a quote can hold. Some were left out.")
    return one_line(filled.about, 300), one_line(filled.customer, 120), lines, {"lines": seen, "doubts": doubts}


def plain_name(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.casefold())
    words = re.findall(r"\w+", "".join(c for c in text if not unicodedata.combining(c)))
    return " ".join(word for word in words if word not in {"mr", "mrs", "ms", "miss", "dr", "the"})


def match_customer(said: str) -> UUID | None:
    """Only a clear, single match is used. Otherwise the owner picks the customer."""
    wanted = set(plain_name(said).split())
    if not wanted:
        return None
    found = [
        row
        for row in Customer.objects.filter(removed_at=None).only("pk", "name", "company")
        if wanted <= set(plain_name(f"{row.name} {row.company}").split())
    ]
    return found[0].pk if len(found) == 1 else None
