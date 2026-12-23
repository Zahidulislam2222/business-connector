"""Stand-ins for HubSpot, Google Calendar and Stripe that behave like the documented services, plus faults."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
from collections import Counter
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, unquote

import httpx

if TYPE_CHECKING:
    from intake.gateway import Answer

GOOGLE_SCOPE = "https://www.googleapis.com/auth/calendar.app.created"


class FakeSpeech:
    """Says what a test put into `text`. `faults` go wrong one by one: an exception, or seconds to wait."""

    def __init__(self) -> None:
        self.text = "Two kitchen taps for Anna Cole and an hour and a half of labour"
        self.faults: list[Any] = []
        self.heard: list[tuple[int, list[str]]] = []

    def worst(self, seconds: int) -> float:
        return 0.002

    async def hear(self, sound: bytes, seconds: int, words: list[str]) -> Answer[str]:
        from intake.gateway import Answer

        self.heard.append((seconds, words))
        await go_wrong(self.faults)
        return Answer(self.text, 1_000)


class FakeWriter:
    """Fills the form with what a test put into `form`."""

    def __init__(self) -> None:
        self.form: dict[str, Any] = {}
        self.faults: list[Any] = []
        self.asked: list[str] = []
        self.photos = 0

    def worst(self, form: Any, text: str, photos: list[bytes]) -> float:
        return 0.004

    async def fill(self, form: Any, text: str, photos: list[bytes]) -> Answer[dict[str, Any]]:
        from intake.gateway import Answer

        self.asked.append(text)
        self.photos += len(photos)
        await go_wrong(self.faults)
        return Answer(self.form, 2_000)


class Gate:
    """A slow answer that lasts exactly until the test opens it, however busy the computer is."""

    def __init__(self) -> None:
        self.arrived, self.opened = asyncio.Event(), asyncio.Event()

    async def hold(self) -> None:
        self.arrived.set()
        await self.opened.wait()


async def go_wrong(faults: list[Any]) -> None:
    fault = faults.pop(0) if faults else None
    if isinstance(fault, Exception):
        raise fault
    if isinstance(fault, Gate):
        await fault.hold()
    elif fault:
        await asyncio.sleep(fault)


class World(httpx.AsyncBaseTransport):
    """`faults` maps "service:METHOD" to a list of things that go wrong, used one by one.

    down: no connection. lost_before: the request never arrived but the answer is lost.
    lost_after: the work was done and then the answer was lost. A whole number: that status, nothing done.
    A number with a point: that many seconds late.
    """

    def __init__(self) -> None:
        self.accounts: dict[str, dict[str, Any]] = {}  # access token -> that business's own data
        self.codes: dict[str, str] = {}
        self.refresh: dict[str, str] = {}
        self.challenges: dict[str, str] = {}
        self.faults: dict[str, list[Any]] = {}
        self.calls: Counter[str] = Counter()
        self.writes: list[str] = []
        self.issued = 0
        self.speech, self.writer = FakeSpeech(), FakeWriter()

    def reset(self) -> None:
        self.faults.clear()
        self.speech.__init__()  # type: ignore[misc]
        self.writer.__init__()  # type: ignore[misc]

    def account(self, name: str) -> dict[str, Any]:
        for data in self.accounts.values():
            if data["name"] == name:
                return data
        data = {"name": name, "contacts": {}, "notes": {}, "calendars": {}, "invoices": [], "charges": []}
        self.accounts["at-" + name] = data
        self.refresh["rt-" + name] = name
        return data

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        await request.aread()
        host = request.url.host
        service = {"api.hubapi.com": "hubspot", "api.hubspot.com": "hubspot", "api.stripe.com": "stripe"}.get(
            host, "google"
        )
        kind = f"{service}:{request.method}"
        self.calls[kind] += 1
        fault = self.faults[kind].pop(0) if self.faults.get(kind) else None
        if isinstance(fault, float):  # a slow answer, in seconds; the work itself is done at the end
            await asyncio.sleep(fault)
        if isinstance(fault, Gate):
            await fault.hold()
        if fault == "down":
            raise httpx.ConnectError("down", request=request)
        if fault == "lost_before":
            raise httpx.ReadTimeout("lost", request=request)
        if isinstance(fault, int):
            return httpx.Response(fault, json={"error": "fault"}, request=request)
        if fault == "garbage":
            return httpx.Response(200, content=b"<html>not json", request=request)
        response = self._answer(service, request)
        response.request = request
        if fault == "lost_after":
            raise httpx.ReadTimeout("lost", request=request)
        return response

    def _answer(self, service: str, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path in {"/token", "/oauth/2026-09/token"}:
            return self._token(service, {k: v[0] for k, v in parse_qs(request.content.decode()).items()})
        if path == "/revoke":
            return httpx.Response(200, json={})
        data = self.accounts.get(request.headers.get("authorization", "").removeprefix("Bearer "))
        if data is None:
            return httpx.Response(401, json={})
        parts = [unquote(p) for p in request.url.raw_path.decode().split("?")[0].split("/")]
        body = json.loads(request.content) if request.content else {}
        return getattr(self, "_" + service)(data, request, parts, body)

    def _token(self, service: str, form: dict[str, str]) -> httpx.Response:
        if form["grant_type"] == "authorization_code":
            name = self.codes.pop(form["code"], None)
            wanted = self.challenges.pop(form["code"], None)
            if wanted:
                made = hashlib.sha256(form.get("code_verifier", "").encode()).digest()
                if base64.urlsafe_b64encode(made).decode().rstrip("=") != wanted:
                    name = None
        else:
            name = self.refresh.get(form["refresh_token"])
        if name is None:
            return httpx.Response(400, json={"error": "invalid_grant"})
        self.issued += 1
        data, access = self.account(name), f"at-{name}-{self.issued}"
        self.accounts[access] = data
        answer = {"access_token": access, "expires_in": 1800, "refresh_token": "rt-" + name}
        return httpx.Response(200, json=answer | {"scope": GOOGLE_SCOPE, "hub_id": 42})

    # HubSpot

    def _hubspot(self, data: Any, request: httpx.Request, parts: list[str], body: Any) -> httpx.Response:
        kind, key = parts[4], parts[5] if len(parts) > 5 else None
        if kind == "notes":
            person = body["filterGroups"][0]["filters"][0]["value"]
            rows = [{"properties": note} for note in data["notes"].get(person, [])]
            return httpx.Response(200, json={"total": len(rows), "results": rows[: body["limit"]]})
        contacts = data["contacts"]
        if key == "search":
            words = body.get("query", "").lower().split()
            rows = [
                {"id": i, "properties": p}
                for i, p in contacts.items()
                if all(any(w in str(v).lower() for v in p.values()) for w in words)
            ]
            return httpx.Response(200, json={"total": len(rows), "results": rows[: body["limit"]]})
        if request.method == "POST":
            person = body["properties"]
            if any(p["email"] == person["email"] for p in contacts.values()):
                return httpx.Response(409, json={})
            new_id = str(1000 + len(contacts))
            contacts[new_id] = {**person, "createdate": datetime.now(UTC).isoformat()}
            self.writes.append(f"{data['name']}:contact:{person['email']}")
            return httpx.Response(201, json={"id": new_id, "properties": contacts[new_id]})
        if request.url.params.get("idProperty") == "email":
            key = next((i for i, p in contacts.items() if p["email"] == key), None)
        if key not in contacts:
            return httpx.Response(404, json={})
        return httpx.Response(200, json={"id": key, "properties": contacts[key]})

    # Google Calendar

    def _google(self, data: Any, request: httpx.Request, parts: list[str], body: Any) -> httpx.Response:
        calendars = data["calendars"]
        if len(parts) == 4:
            new_id = f"{data['name']}{len(calendars)}@group.calendar.google.com"
            calendars[new_id] = {}
            self.writes.append(f"{data['name']}:calendar")
            return httpx.Response(200, json={"id": new_id})
        if parts[4] not in calendars:
            return httpx.Response(404, json={})
        events, key = calendars[parts[4]], parts[6] if len(parts) > 6 else None
        if request.method == "GET" and key is None:
            params = request.url.params
            rows = [e for e in events.values() if e["status"] != "cancelled"]
            if "timeMin" in params:
                begin, end = (datetime.fromisoformat(params[n]) for n in ("timeMin", "timeMax"))
                rows = [
                    e
                    for e in rows
                    if datetime.fromisoformat(e["start"]["dateTime"]) < end
                    and datetime.fromisoformat(e["end"]["dateTime"]) > begin
                ]
            return httpx.Response(200, json={"items": sorted(rows, key=lambda e: e["start"]["dateTime"])})
        if request.method == "POST":
            if body["id"] in events:
                return httpx.Response(409, json={})
            events[body["id"]] = {**body, "status": "confirmed", "etag": f'"{len(events)}"'}
            self.writes.append(f"{data['name']}:booking:{body['summary']}")
            return httpx.Response(200, json=events[body["id"]])
        event = events.get(key)
        if event is None:
            return httpx.Response(404, json={})
        if request.method == "GET":
            return httpx.Response(200, json=event)
        if event["status"] == "cancelled":
            return httpx.Response(410, json={})
        if request.headers.get("if-match") != event["etag"]:
            return httpx.Response(412, json={})
        event["status"] = "cancelled"
        self.writes.append(f"{data['name']}:cancel:{event['summary']}")
        return httpx.Response(204)

    # Stripe

    def _stripe(self, data: Any, request: httpx.Request, parts: list[str], body: Any) -> httpx.Response:
        if request.method != "GET":
            return httpx.Response(403, json={})
        params, rows = request.url.params, data[parts[2]]
        if "status" in params:
            rows = [r for r in rows if r["status"] == params["status"]]
        if "starting_after" in params:
            rows = rows[[r["id"] for r in rows].index(params["starting_after"]) + 1 :]
        size = int(params["limit"])
        return httpx.Response(200, json={"data": rows[:size], "has_more": len(rows) > size})
