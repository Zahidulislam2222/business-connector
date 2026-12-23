"""The one rule for sums and tax. Whole pence only. Both apps repeat it for a preview and pass the same cases
(contract/rules/totals.json); what counts is always the server's result.

1. A line is quantity times price, rounded half up to a whole penny.
2. Tax is worked out once for each rate, on the sum of its lines, rounded half up.
3. When prices include tax, the net amount of a rate is its sum divided by (1 + rate), rounded half up, and the
   tax is the rest. Each line's net amount is the running net amount minus what earlier lines already took, so
   the lines always add up to the net total.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

ONE = Decimal(1)
HUNDRED = Decimal(100)


def whole(value: Decimal) -> int:
    return int(value.quantize(ONE, ROUND_HALF_UP))


@dataclass(frozen=True)
class Item:
    quantity: Decimal
    price: int | None  # None: the line still needs a price
    percent: Decimal | None  # None: no tax on this line


@dataclass
class Group:
    """All lines with one tax rate."""

    percent: Decimal
    net: int = 0
    tax: int = 0


@dataclass
class Totals:
    line_net: list[int | None] = field(default_factory=list)
    line_shown: list[int | None] = field(default_factory=list)  # quantity times price, as the prices are written
    groups: list[Group] = field(default_factory=list)
    net: int = 0
    tax: int = 0
    total: int = 0
    complete: bool = True


def work_out(items: list[Item], *, prices_include_tax: bool) -> Totals:
    result = Totals()
    sums: dict[Decimal | None, int] = {}
    nets: dict[Decimal | None, int] = {}
    for item in items:
        if item.price is None:
            result.line_net.append(None)
            result.line_shown.append(None)
            result.complete = False
            continue
        shown = whole(item.quantity * item.price)
        rate = item.percent.normalize() if item.percent is not None else None
        before = nets.get(rate, 0)
        sums[rate] = sums.get(rate, 0) + shown
        if prices_include_tax and rate is not None:
            nets[rate] = whole(sums[rate] * HUNDRED / (HUNDRED + rate))
        else:
            nets[rate] = sums[rate]
        result.line_shown.append(shown)
        result.line_net.append(nets[rate] - before)
    for rate in sorted(r for r in sums if r is not None):
        tax = sums[rate] - nets[rate] if prices_include_tax else whole(nets[rate] * rate / HUNDRED)
        result.groups.append(Group(rate, nets[rate], tax))
    result.net = sum(nets.values())
    result.tax = sum(group.tax for group in result.groups)
    result.total = result.net + result.tax
    return result


# How amounts are written. A currency that is not listed is refused.
CURRENCIES = {"GBP": ("£", 2), "EUR": ("€", 2), "USD": ("$", 2), "BDT": ("৳", 2)}


def written(amount: int, currency: str) -> str:
    sign, places = CURRENCIES[currency]
    whole_part, rest = divmod(abs(amount), 10**places)
    return f"{'-' if amount < 0 else ''}{sign}{whole_part:,}.{rest:0{places}d}"


def number_text(value: Decimal) -> str:
    text = f"{value.normalize():f}"
    return text
