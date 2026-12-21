"""HubSpot customers and their notes."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from ..clean import one_line, person_name, plain
from ..settings import Settings
from .http import NotFound, ProviderHttp, Unavailable, Unsure

PROVIDER = "hubspot"
PROPERTIES = ["firstname", "lastname", "email", "phone", "company", "lifecyclestage", "createdate"]


def _customer(record: dict[str, Any]) -> dict[str, str]:
    values = record.get("properties") or {}
    return {
        "customer_id": str(record.get("id", "")),
        "name": person_name(values.get("firstname"), values.get("lastname"), values.get("email")),
        "email": one_line(values.get("email"), 254),
        "phone": one_line(values.get("phone"), 60),
        "company": one_line(values.get("company"), 200),
        "stage": one_line(values.get("lifecyclestage"), 60),
        "added": one_line(values.get("createdate"), 40),
    }


class HubSpot:
    def __init__(self, http: ProviderHttp, settings: Settings, token: str) -> None:
        self._http, self._settings = http, settings
        self._headers = {"Authorization": "Bearer " + token}

    def _url(self, *parts: str) -> str:
        return "/".join([self._settings.hubspot_objects_url, *(quote(part, safe="") for part in parts)])

    async def _search(self, kind: str, body: dict[str, Any]) -> tuple[list[dict[str, Any]], int]:
        found = await self._http.read(
            PROVIDER, "POST", self._url(kind, "search"), headers=self._headers, json=body
        )
        rows = found.get("results")
        if not isinstance(rows, list):
            raise Unavailable(PROVIDER)
        return rows, int(found.get("total", len(rows)))

    async def _one(self, key: str, **params: str) -> dict[str, str]:
        params["properties"] = ",".join(PROPERTIES)
        return _customer(
            await self._http.read(
                PROVIDER, "GET", self._url("contacts", key), headers=self._headers, params=params
            )
        )

    async def check(self) -> None:
        await self._search("contacts", {"limit": 1, "properties": ["email"]})

    async def find(self, words: str) -> tuple[list[dict[str, str]], int]:
        rows, total = await self._search(
            "contacts", {"query": words, "limit": self._settings.customer_results, "properties": PROPERTIES}
        )
        return [_customer(row) for row in rows], total

    async def customer(self, customer_id: str) -> dict[str, str]:
        return await self._one(customer_id)

    async def by_email(self, email: str) -> dict[str, str] | None:
        try:
            return await self._one(email, idProperty="email")
        except NotFound:
            return None

    async def notes(self, customer_id: str) -> list[dict[str, str]]:
        linked = {"propertyName": "associations.contact", "operator": "EQ", "value": customer_id}
        rows, _ = await self._search(
            "notes",
            {
                "filterGroups": [{"filters": [linked]}],
                "sorts": [{"propertyName": "hs_timestamp", "direction": "DESCENDING"}],
                "properties": ["hs_note_body", "hs_timestamp"],
                "limit": self._settings.note_results,
            },
        )
        values = [row.get("properties") or {} for row in rows]
        return [
            {
                "written": one_line(value.get("hs_timestamp"), 40),
                "text": plain(value.get("hs_note_body"), self._settings.note_characters),
            }
            for value in values
        ]

    async def add(self, first_name: str, last_name: str, email: str, phone: str) -> str:
        values = {"firstname": first_name, "lastname": last_name, "email": email, "phone": phone}
        made = await self._http.change(
            PROVIDER,
            "POST",
            self._url("contacts"),
            headers=self._headers,
            json={"properties": {name: value for name, value in values.items() if value}},
        )
        if not made.get("id"):
            raise Unsure(PROVIDER)
        return str(made["id"])
