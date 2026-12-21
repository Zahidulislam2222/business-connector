"""Stripe test mode, read only: who has not paid, and recent payments."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from ..clean import one_line
from ..settings import Settings
from .http import ProviderHttp, ProviderProblem, Unavailable

PROVIDER = "stripe"
# https://docs.stripe.com/currencies: amounts are in the smallest unit; these differ from two decimals.
NO_DECIMALS = frozenset(["bif", "clp", "djf", "gnf", "jpy", "kmf", "krw", "mga", "pyg", "rwf", "vnd"])
NO_DECIMALS |= {"vuv", "xaf", "xof", "xpf"}
THREE_DECIMALS = frozenset(["bhd", "jod", "kwd", "omr", "tnd"])


def money(amount: int, currency: str) -> str:
    places = 0 if currency in NO_DECIMALS else 3 if currency in THREE_DECIMALS else 2
    return f"{Decimal(amount).scaleb(-places):,.{places}f} {currency.upper()}"


class Stripe:
    def __init__(self, http: ProviderHttp, settings: Settings, key: str) -> None:
        self._http, self._settings = http, settings
        self._headers = {"Authorization": "Bearer " + key, "Stripe-Version": settings.stripe_api_version}

    async def _page(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        page = await self._http.read(
            PROVIDER, "GET", f"{self._settings.stripe_api_url}/{path}", headers=self._headers, params=params
        )
        if not isinstance(page.get("data"), list):
            raise Unavailable(PROVIDER)
        if any(row.get("livemode") is not False for row in page["data"]):
            raise ProviderProblem(PROVIDER, "Only Stripe test data is allowed here.")
        return page

    async def _all(self, path: str, params: dict[str, Any]) -> tuple[list[dict[str, Any]], bool]:
        query = {**params, "limit": self._settings.provider_page_size}
        found: list[dict[str, Any]] = []
        for _ in range(self._settings.provider_max_pages):
            page = await self._page(path, query)
            found += page["data"]
            if not page.get("has_more") or not page["data"]:
                return found, True
            query["starting_after"] = page["data"][-1]["id"]
        return found, False

    async def check(self) -> None:
        for path in ("invoices", "charges"):
            await self._page(path, {"limit": 1})

    async def unpaid(self, now: datetime) -> tuple[list[dict[str, Any]], bool]:
        rows, complete = await self._all("invoices", {"status": "open"})
        customers: dict[str, dict[str, Any]] = {}
        for row in rows:
            left, currency = int(row.get("amount_remaining") or 0), str(row.get("currency", ""))
            if left <= 0:
                continue
            email = one_line(row.get("customer_email"), 254)
            person = customers.setdefault(
                str(row.get("customer") or row["id"]),
                {
                    "name": one_line(row.get("customer_name"), 200) or email or "No name",
                    "email": email,
                    "owed": {},
                    "invoices": [],
                },
            )
            due = datetime.fromtimestamp(row["due_date"], UTC) if row.get("due_date") else None
            person["owed"][currency] = person["owed"].get(currency, 0) + left
            person["invoices"].append(
                {
                    "number": one_line(row.get("number") or row["id"], 80),
                    "amount": money(left, currency),
                    "due": due,
                    "late": due is not None and due < now,
                }
            )
        return list(customers.values()), complete

    async def payments(self, since: datetime) -> tuple[list[dict[str, Any]], bool]:
        rows, complete = await self._all("charges", {"created[gte]": int(since.timestamp())})
        payments = []
        for row in rows:
            billing = row.get("billing_details") or {}
            currency = str(row.get("currency", ""))
            refunded = int(row.get("amount_refunded") or 0)
            payments.append(
                {
                    "when": datetime.fromtimestamp(row["created"], UTC),
                    "name": one_line(billing.get("name"), 200) or one_line(billing.get("email"), 200) or "No name",
                    "amount": money(int(row.get("amount") or 0), currency),
                    "result": "paid" if row.get("status") == "succeeded" else one_line(row.get("status"), 30),
                    "refunded": money(refunded, currency) if refunded else "",
                }
            )
        return payments, complete
