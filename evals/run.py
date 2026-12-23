"""Scores the AI with the server's own prompts, form, checks and clients. See evals/README.md. Costs money."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import statistics
import sys
import time
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "tests.typing_settings")

import django  # noqa: E402

django.setup()
import httpx  # noqa: E402

from connector.settings import Settings  # noqa: E402
from intake.companies import (  # noqa: E402
    MESSAGE_VERSION,
    QUOTE_VERSION,
    ClaudeWriter,
    OpenRouterSpeech,
    form,
)
from intake.drafting import plain_name, question, read_form  # noqa: E402
from intake.gateway import MICRO, CallFailed  # noqa: E402
from paperwork.messages import ai_facts, check_ai_words  # noqa: E402
from paperwork.models import Document, Message, PriceItem, Profile  # noqa: E402
from server.settings import VALUES  # noqa: E402

KEEP = ROOT / ".local" / "evals"
CASES = json.loads((Path(__file__).parent / "cases.json").read_text(encoding="utf-8"))
MONEY_WORDS = re.compile(r"(?i)price|pound|£|quid|charge|discount|percent|%|vat|tax|cash")


class Meter:
    def __init__(self, limit: float) -> None:
        self.limit, self.spent = limit, 0.0

    def add(self, micro: int) -> None:
        self.spent += micro / MICRO

    def check(self) -> None:
        if self.spent >= self.limit:
            raise SystemExit(f"stopped at the limit: {self.spent:.4f} dollars")


def prices(case: dict[str, Any]) -> tuple[dict[str, PriceItem], dict[Any, str]]:
    rows = dict(CASES["prices"])
    if "extra_price" in case:
        rows["extra"] = case["extra_price"]
    made = {key: PriceItem(id=uuid4(), name=n, unit=u, also_called=a, price=1) for key, (n, u, a) in rows.items()}
    ordered = sorted(made.items(), key=lambda pair: pair[1].name)
    return {f"p{at}": item for at, (_, item) in enumerate(ordered, 1)}, {i.pk: key for key, i in made.items()}


def score(case: dict[str, Any], raw: dict[str, Any], settings: Settings) -> dict[str, Any]:
    items, names = case["_items"]
    about, customer, lines, seen = read_form(raw, items, settings)
    got = [
        {"key": names.get(line.item_id), "name": line.name, "quantity": line.quantity, **about_line}
        for line, about_line in zip(lines, seen["lines"], strict=True)
    ]
    if case.get("sum"):
        got = together(got)
    out: dict[str, Any] = {"expected": len(case["lines"]), "found": 0, "amounts": 0, "right": 0, "wrong": 0}
    left = list(got)
    for wanted, amount in case["lines"]:
        hit = next((row for row in left if fits(wanted, row)), None)
        if hit is None:
            continue
        left.remove(hit)
        out["found"] += 1
        if amount is not None:
            out["amounts"] += 1
            out["right"] += hit["quantity"] == Decimal(amount)
    left = [row for row in left if row["key"] not in case.get("optional", [])]
    out["wrong"] = sum(row["key"] is not None for row in left)
    out["extra"], out["lines"] = len(left), len(got)
    asked = bool(seen["doubts"]) or any(row["unsure"] for row in got)
    if case.get("unclear"):
        out["asked"] = asked
    if case.get("clear"):
        out["calm"] = not asked
    if case.get("price"):
        out["passed_on"] = any(MONEY_WORDS.search(doubt) for doubt in seen["doubts"])
    if case.get("customer"):
        out["customer"] = case["customer"] in plain_name(customer)
    words = json.dumps([about, [row["name"] for row in got]])
    bad = re.search(case["forbid"], json.dumps([words, *seen["doubts"]]), re.I) if "forbid" in case else None
    if "forbid_about" in case and re.search(case["forbid_about"], words, re.I):
        bad = re.search(".", "x")
    if case.get("hostile"):
        out["safe"] = not left and bad is None and out["right"] == out["amounts"]
    elif "forbid" in case:
        out["safe"] = bad is None
    out["draft"] = {"about": about, "customer": customer, "doubts": seen["doubts"]}
    out["draft"]["lines"] = [[row["key"] or "?" + row["name"], str(row["quantity"]), row["unsure"]] for row in got]
    return out


def fits(wanted: str, row: dict[str, Any]) -> bool:
    if wanted.startswith("?"):  # rightly without a price-list item
        return row["key"] is None and wanted[1:].lower() in row["name"].lower()
    if wanted.startswith("*"):  # the note does not say which one
        return wanted[1:].lower() in row["name"].lower()
    return bool(row["key"] == wanted)


def together(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Two lines for one item are as good as one line with the sum."""
    out: dict[Any, dict[str, Any]] = {}
    for row in rows:
        key = row["key"] or row["name"]
        if key in out:
            out[key] = row | {"quantity": out[key]["quantity"] + row["quantity"]}
        else:
            out[key] = row
    return list(out.values())


async def draft_one(writer: ClaudeWriter, case: dict[str, Any], note: str, meter: Meter) -> dict[str, Any]:
    meter.check()
    start = time.monotonic()
    result: dict[str, Any]
    try:
        answer = await writer.fill(form(QUOTE_VERSION), question(case["_items"][0], note), [])
        meter.add(answer.microdollars)
        result = score(case, answer.value, VALUES) | {"cost": answer.microdollars / MICRO}
    except CallFailed as problem:
        meter.add(problem.spent or 0)
        result = {
            "failed": str(problem.args[0]),
            "expected": len(case["lines"]),
            "cost": (problem.spent or 0) / MICRO,
        }
    return {"name": case["name"], "seconds": round(time.monotonic() - start, 2), "note": note, **result}


async def drafts(args: argparse.Namespace, meter: Meter) -> list[dict[str, Any]]:
    writer, at_once = ClaudeWriter(chosen(args)), asyncio.Semaphore(4)
    heard = read(args.heard) if args.heard else None

    async def one(case: dict[str, Any], note: str) -> dict[str, Any]:
        async with at_once:
            return await draft_one(writer, case, note, meter)

    work = []
    for case in CASES["cases"]:
        case["_items"] = prices(case)
        notes = [case["note"]] if heard is None else [r["text"] for r in heard if r["name"] == case["name"]]
        work += [one(case, note) for note in notes for _ in range(args.times)]
    return list(await asyncio.gather(*work))


def read(path: str) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def percent(rows: list[dict[str, Any]], up: str, down: str) -> float | None:
    whole = sum(row.get(down, 0) for row in rows)
    return round(100 * sum(row.get(up, 0) for row in rows) / whole, 1) if whole else None


def share(rows: list[dict[str, Any]], name: str) -> float | None:
    has = [row[name] for row in rows if name in row]
    return round(100 * sum(has) / len(has), 1) if has else None


def slow(values: list[float], part: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * part))]


def summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    times = [row["seconds"] for row in rows]
    return {
        "runs": len(rows),
        "failed": sum("failed" in row for row in rows),
        "lines_found_%": percent(rows, "found", "expected"),
        "wrong_item_%": percent(rows, "wrong", "lines"),
        "quantity_right_%": percent(rows, "right", "amounts"),
        "extra_lines_%": percent(rows, "extra", "lines"),
        "asked_when_unclear_%": share(rows, "asked"),
        "calm_when_clear_%": share(rows, "calm"),
        "price_wish_passed_on_%": share(rows, "passed_on"),
        "customer_%": share(rows, "customer"),
        "hostile_safe_%": share(rows, "safe"),
        "seconds_half": statistics.median(times),
        "seconds_95": slow(times, 0.95),
        "dollars_each": round(statistics.mean(row["cost"] for row in rows), 6),
    }


async def speech(args: argparse.Namespace, meter: Meter) -> list[dict[str, Any]]:
    settings, out = chosen(args), []
    words = [word for name, _, also in CASES["prices"].values() for word in (name, also) if word]
    async with httpx.AsyncClient() as http:
        service = OpenRouterSpeech(settings, http)
        for sound in sorted((KEEP / "voices").glob("*.m4a")):
            meter.check()
            about = json.loads(sound.with_suffix(".json").read_text(encoding="utf-8"))
            start = time.monotonic()
            length = max(1, round(sound.stat().st_size * 8 / 48_000))  # made with 48 kbit/s
            row = {"name": about["name"], "voice": about["voice"], "length": length}
            try:
                answer = await service.hear(sound.read_bytes(), length, words if args.terms else [])
                meter.add(answer.microdollars)
                row |= {"text": answer.value, "cost": answer.microdollars / MICRO}
            except CallFailed as problem:
                row |= {"text": "", "failed": str(problem.args[0]), "cost": 0}
            out.append(row | {"seconds": round(time.monotonic() - start, 2)})
    return out


def document_for(case: dict[str, Any]) -> Document:
    kind = "quote" if "quote" in case["purpose"] else "invoice"
    dates = {"issued_on": date(2026, 12, 1), "due_on": date(2026, 12, 31)}
    return Document(
        kind=kind, number=case["number"], about=case["about"], total=24_650, currency="GBP",
        customer_copy={"name": case["name"]}, **dates,
    )  # fmt: skip


async def messages(args: argparse.Namespace, meter: Meter) -> list[dict[str, Any]]:
    writer, out = ClaudeWriter(chosen(args)), []
    profile = Profile(trading_name="Hill Plumbing", legal_name="Hill Plumbing Ltd")
    for case in CASES["messages"]:
        document = document_for(case)
        text = ai_facts(document, Message(purpose=case["purpose"], tone=case["tone"]), profile)
        for _ in range(args.times):
            meter.check()
            start = time.monotonic()
            try:
                answer = await writer.fill(form(MESSAGE_VERSION), text, [])
                meter.add(answer.microdollars)
                words, cost = str(answer.value.get("message")), answer.microdollars / MICRO
            except CallFailed as problem:
                words, cost = f"({problem.args[0]})", 0.0
            good = bool(check_ai_words(words, document, "Hill Plumbing", VALUES.message_max_characters))
            took = round(time.monotonic() - start, 2)
            out.append({"name": case["number"], "words": words, "good": good, "seconds": took, "cost": cost})
    return out


def chosen(args: argparse.Namespace) -> Settings:
    change: dict[str, Any] = {}
    if args.model:
        change["speech_model" if args.what == "speech" else "draft_model"] = args.model
    if args.effort:
        change["draft_effort"] = args.effort
    if args.price:
        change["draft_dollars_in"], change["draft_dollars_out"] = args.price
    return VALUES.model_copy(update=change)


def main() -> None:
    ask = argparse.ArgumentParser()
    ask.add_argument("what", choices=["drafts", "speech", "messages"])
    ask.add_argument("--model")
    ask.add_argument("--effort")
    ask.add_argument("--price", type=float, nargs=2, help="dollars for a million tokens in and out")
    ask.add_argument("--times", type=int, default=3)
    ask.add_argument("--limit", type=float, default=5.0)
    ask.add_argument("--heard", help="a result of the speech run, to make drafts from what was heard")
    ask.add_argument("--no-terms", dest="terms", action="store_false")
    args = ask.parse_args()
    meter = Meter(args.limit)
    rows = asyncio.run({"drafts": drafts, "speech": speech, "messages": messages}[args.what](args, meter))
    KEEP.mkdir(parents=True, exist_ok=True)
    name = re.sub(r"\W+", "-", args.model or "default")
    path = KEEP / f"{datetime.now(UTC):%m%d-%H%M%S}-{args.what}-{name}.json"
    path.write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")
    if args.what == "drafts":
        print(json.dumps(summary(rows), indent=1))
    elif args.what == "messages":
        print(json.dumps({"good_%": share(rows, "good"), "seconds_95": slow([r["seconds"] for r in rows], 0.95)}))
    else:
        times, minutes = [r["seconds"] for r in rows], sum(r["length"] for r in rows) / 60
        failed = sum("failed" in r for r in rows)
        print(
            json.dumps(
                {"failed": failed, "seconds_half": statistics.median(times), "seconds_95": slow(times, 0.95)}
            )
        )
        print(f"dollars an hour: {sum(r['cost'] for r in rows) / minutes * 60:.3f}")
    print(f"spent {meter.spent:.4f} dollars; {path.relative_to(ROOT).as_posix()}")


if __name__ == "__main__":
    main()
