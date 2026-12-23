"""The contract file is up to date, and the shared rule cases hold on the server."""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from apps import App
from checks import check
from conftest import Business

from api.contract import CONTRACT, as_text, openapi


def cases(name: str) -> list[dict[str, Any]]:
    return list(json.loads((CONTRACT / "rules" / name).read_text(encoding="utf-8"))["cases"])


def test_the_contract_file_is_up_to_date() -> None:
    written = (CONTRACT / "openapi.json").read_text(encoding="utf-8")
    check(written == as_text(openapi()), "run: uv run python manage.py write_contract")


@pytest.mark.parametrize("case", cases("totals.json"), ids=lambda case: case["name"])
def test_sums(case: dict[str, Any]) -> None:
    from paperwork.totals import Item, work_out

    def percent(text: str | None) -> Decimal | None:
        return Decimal(text) if text is not None else None

    items = [Item(Decimal(row["quantity"]), row["price"], percent(row["tax_percent"])) for row in case["lines"]]
    seen = work_out(items, prices_include_tax=case["prices_include_tax"])
    taxes = [{"percent": f"{g.percent.normalize():f}", "net": g.net, "tax": g.tax} for g in seen.groups]
    result = {
        "amounts": seen.line_shown,
        "nets": seen.line_net,
        "taxes": taxes,
        "net": seen.net,
        "tax": seen.tax,
        "total": seen.total,
        "complete": seen.complete,
    }
    check(result == case["result"], result, case["result"])


def test_how_money_is_written() -> None:
    from paperwork.totals import written

    for case in cases("money.json"):
        check(written(case["amount"], case["currency"]) == case["written"], case)


def test_what_is_signed() -> None:
    from api.access import approval_text

    for case in cases("approval.json"):
        text = approval_text(*(case[name] for name in ("command", "target", "fingerprint", "command_id")))
        check(text.decode() == case["text"], text)


async def test_what_can_be_done_in_each_state(shop: Business, monkeypatch: pytest.MonkeyPatch) -> None:
    """Tries everything in every state. What the table allows works, and nothing else does."""
    monkeypatch.setitem(shop.settings.__dict__, "app_rate", 100_000)
    phone = await (await App(shop).sign_in()).ready()

    async def make(kind: str, state: str) -> dict[str, Any]:
        if kind == "credit_note":
            body = {"id": str(uuid4()), "reason": "Wrong"}
            made = await phone.do("POST", f"/documents/{(await make('invoice', 'issued'))['id']}/credit", body)
            return made if state == "draft" else await phone.issue(made)
        made = await phone.draft(kind=kind)
        if state == "draft":
            return made
        made = await phone.issue(made)
        if state in ("accepted", "declined", "paid"):
            return await phone.mark(made, state)
        if state == "invoiced":
            await phone.mark(made, "accepted")
            new = await phone.do("POST", f"/documents/{made['id']}/invoice", {"id": str(uuid4())})
            await phone.issue(new)
        if state == "credited":
            body = {"id": str(uuid4()), "reason": "Wrong"}
            await phone.issue(await phone.do("POST", f"/documents/{made['id']}/credit", body))
        return dict(await phone.do("GET", f"/documents/{made['id']}"))

    async def works(document: dict[str, Any], word: str) -> bool:
        path, new = f"/documents/{document['id']}", str(uuid4())
        kind = document["kind"]
        edit = {"version": document["version"], "kind": kind, "days": 3, "customer_id": phone.anna, "lines": []}
        purpose = "send_quote" if kind == "quote" else "send_invoice"
        approval = phone.approval("issue", document["id"], document["fingerprint"])
        calls: dict[str, tuple[str, str, Any]] = {
            "edit": ("PUT", path, edit),
            "discard": ("POST", path + "/remove", None),
            "issue": ("POST", path + "/issue", {"approval": approval | {"fingerprint": document["fingerprint"]}}),
            "message": ("POST", path + "/message", {"id": new, "purpose": purpose}),
            "invoice": ("POST", path + "/invoice", {"id": new}),
            "credit": ("POST", path + "/credit", {"id": new, "reason": "Wrong"}),
            **{
                w: ("POST", path + "/mark", {"key": new, "mark": w})
                for w in ("accepted", "declined", "paid", "undo")
            },
        }
        return (await phone.send(*calls[word])).status_code == 200

    words = ("edit", "discard", "issue", "message", "invoice", "credit", "accepted", "declined", "paid", "undo")
    # Asking again for what is already so answers with what is there, so these are no real steps.
    repeats = {("issue", s) for s in ("issued", "accepted", "declined", "invoiced", "paid", "credited")}
    repeats |= {(word, word) for word in words} | {("undo", "issued")}
    for case in cases("states.json"):
        for word in words:
            if (word, case["state"]) in repeats:
                continue
            document = await make(case["kind"], case["state"])
            check(document["state"] == case["state"], document)
            check(await works(document, word) == (word in case["can"]), case, word)


def test_the_web_page_colors_a_state_like_the_apps() -> None:
    from api.pages import tone_of

    for case in cases("tones.json"):
        check(tone_of(case["kind"], case["state"]) == case["tone"], case)
