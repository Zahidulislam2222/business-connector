"""The PDF of an issued document. The text goes to the maker as plain data; nothing outside the folder is read."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import typst

from .messages import day_words
from .models import Document, DocumentLine
from .totals import Totals, number_text, written

log = logging.getLogger("connector.paper")
HERE = Path(__file__).parent
TITLES = {"quote": "Quote", "invoice": "Invoice", "credit_note": "Credit note"}


def address_lines(*texts: str) -> list[str]:
    return [line.strip() for text in texts for line in str(text or "").splitlines() if line.strip()]


def paper_data(document: Document, lines: list[DocumentLine], totals: Totals) -> dict[str, Any]:
    business, customer = document.business_copy or {}, document.customer_copy or {}
    label, currency = business["tax_label"], document.currency
    trading = business["trading_name"] or business["legal_name"]
    taxed = any(line.tax_percent is not None for line in lines)
    title = f"{label} invoice" if document.kind == "invoice" and taxed else TITLES[document.kind]
    facts = [["Number", document.number], ["Date", day_words(document.issued_on)]]
    if document.kind == "quote":
        facts.append(["Valid until", day_words(document.due_on)])
    if document.kind == "invoice":
        facts += [["Supply date", day_words(document.supply_on)], ["Due", day_words(document.due_on)]]
    if document.corrects:
        facts.append(["Corrects invoice", document.corrects.number])
        facts.append(["Invoice date", day_words(document.corrects.issued_on)])

    about_business = address_lines(business["address"], business["phone"], business["email"])
    if trading != business["legal_name"]:
        about_business.insert(0, f"Trading name of {business['legal_name']}")
    if business["legal_address"] and business["legal_address"] != business["address"]:
        about_business.append("Address for legal papers: " + ", ".join(address_lines(business["legal_address"])))
    if business["tax_number"]:
        about_business.append(f"{label} number: {business['tax_number']}")

    columns = ["Item", "Quantity", "Unit price", *([label] if taxed else []), "Net" if taxed else "Amount"]
    rows = []
    for line in lines:
        rate = f"{number_text(line.tax_percent)}%" if line.tax_percent is not None else "-"
        rows.append(
            [
                line.name,
                f"{number_text(line.quantity)} {line.unit}".strip(),
                written(line.price or 0, currency),
                *([rate] if taxed else []),
                written(line.net or 0, currency),
            ]
        )
    sums = [["Net", written(document.net, currency)]] if taxed else []
    sums += [
        [
            f"{label} {number_text(group.percent)}% on {written(group.net, currency)}",
            written(group.tax, currency),
        ]
        for group in totals.groups
    ]
    parts = [["Reason", document.reason]] if document.reason else []
    if document.notes:
        parts.append(["Notes", document.notes])
    if document.kind == "invoice" and business["payment_words"]:
        parts.append(["How to pay", business["payment_words"]])
    if document.kind != "credit_note" and business["terms"]:
        parts.append(["Terms", business["terms"]])
    if taxed and document.prices_include_tax:
        parts.append(["Prices", f"Unit prices include {label}. The amounts in the last column do not."])
    return {
        "heading": f"{title} {document.number}",
        "title": title,
        "to_label": {"quote": "Quote for", "invoice": "Bill to", "credit_note": "Credit to"}[document.kind],
        "business": {"name": trading, "lines": about_business},
        "facts": facts,
        "customer": {
            "name": customer["name"],
            "lines": address_lines(customer["company"], customer["address"], customer["email"], customer["phone"]),
        },
        "about": document.about,
        "columns": columns,
        "lines": rows,
        "sums": sums,
        "total": [
            "Total credited" if document.kind == "credit_note" else "Total",
            written(document.total, currency),
        ],
        "parts": parts,
    }


def make_pdf(data: dict[str, Any]) -> bytes:
    def compile_(**more: Any) -> Any:
        return typst.compile(
            str(HERE / "papers" / "document.typ"),
            root=str(HERE / "papers"),
            font_paths=[str(HERE / "fonts")],
            ignore_system_fonts=True,
            sys_inputs={"data": json.dumps(data)},
            **more,
        )

    try:
        made = compile_(pdf_standards="ua-1")
    except typst.TypstError:
        # The accessible kind refuses a letter without a glyph. Issuing already checks for that (letters.py), but
        # an issued document must have its paper in any case: here such a letter shows as an empty box.
        log.warning("a PDF was made without the accessible standard")
        made = compile_()
    if not isinstance(made, bytes):
        raise TypeError("the PDF maker gave no single file")
    return made
