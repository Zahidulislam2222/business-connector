"""The booking calendar this app made in the owner's Google account. Google hides every other calendar."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, TypedDict
from urllib.parse import quote
from zoneinfo import ZoneInfo

from ..clean import one_line, plain
from ..settings import Settings
from .http import Changed, NotFound, ProviderHttp, Unavailable, Unsure

PROVIDER = "google"
PAGE_SIZE = 250


class Booking(TypedDict):
    booking_id: str
    title: str
    start: datetime
    end: datetime
    all_day: bool
    notes: str
    busy: bool
    version: str


def _moment(value: dict[str, Any], zone: ZoneInfo) -> datetime:
    if "dateTime" in value:
        return datetime.fromisoformat(value["dateTime"]).astimezone(zone)
    return datetime.combine(date.fromisoformat(value["date"]), datetime.min.time(), zone)


def _booking(event: dict[str, Any], zone: ZoneInfo) -> Booking:
    try:
        start, end = _moment(event["start"], zone), _moment(event["end"], zone)
    except (KeyError, TypeError, ValueError) as problem:
        raise Unavailable(PROVIDER) from problem
    return {
        "booking_id": str(event.get("id", "")),
        "title": one_line(event.get("summary"), 200) or "No title",
        "start": start,
        "end": end,
        "all_day": "date" in event["start"],
        "notes": plain(event.get("description"), 500),
        "busy": event.get("transparency") != "transparent",
        "version": str(event.get("etag", "")),
    }


async def make_calendar(http: ProviderHttp, settings: Settings, token: str, zone: ZoneInfo) -> str:
    made = await http.change(
        PROVIDER,
        "POST",
        f"{settings.google_calendar_url}/calendars",
        headers={"Authorization": "Bearer " + token},
        json={"summary": settings.google_calendar_name, "timeZone": zone.key},
    )
    if not made.get("id"):
        raise Unsure(PROVIDER)
    return str(made["id"])


class GoogleCalendar:
    def __init__(
        self, http: ProviderHttp, settings: Settings, token: str, calendar_id: str, zone: ZoneInfo
    ) -> None:
        self._http, self._settings, self._zone = http, settings, zone
        self.calendar_id = calendar_id
        self._headers = {"Authorization": "Bearer " + token}

    def _url(self, event_id: str | None = None) -> str:
        base = f"{self._settings.google_calendar_url}/calendars/{quote(self.calendar_id, safe='')}/events"
        return base if event_id is None else f"{base}/{quote(event_id, safe='')}"

    async def usable(self) -> bool:
        try:
            await self._http.read(PROVIDER, "GET", self._url(), headers=self._headers, params={"maxResults": 1})
        except NotFound:
            return False
        return True

    async def between(self, start: datetime, end: datetime) -> tuple[list[Booking], bool]:
        """Bookings that touch [start, end) in order, and whether the list is complete."""
        params: dict[str, Any] = {
            "timeMin": start.isoformat(),
            "timeMax": end.isoformat(),
            "singleEvents": "true",
            "orderBy": "startTime",
            "maxResults": PAGE_SIZE,
        }
        found: list[Booking] = []
        for _ in range(self._settings.provider_max_pages):
            page = await self._http.read(PROVIDER, "GET", self._url(), headers=self._headers, params=params)
            if not isinstance(page.get("items"), list):
                raise Unavailable(PROVIDER)
            found += [_booking(event, self._zone) for event in page["items"] if event.get("status") != "cancelled"]
            if not page.get("nextPageToken"):
                return found, True
            params["pageToken"] = page["nextPageToken"]
        return found, False

    async def booking(self, booking_id: str) -> Booking | None:
        try:
            event = await self._http.read(PROVIDER, "GET", self._url(booking_id), headers=self._headers)
        except NotFound:
            if not await self.usable():  # the whole calendar is gone, so a missing booking proves nothing
                raise Unavailable(PROVIDER, "The booking calendar could not be opened.") from None
            return None
        return None if event.get("status") == "cancelled" else _booking(event, self._zone)

    async def add(self, event_id: str, title: str, start: datetime, end: datetime, notes: str) -> None:
        made = await self._http.change(
            PROVIDER,
            "POST",
            self._url(),
            headers=self._headers,
            params={"sendUpdates": "none"},
            json={
                "id": event_id,
                "summary": title,
                "description": notes,
                "start": {"dateTime": start.isoformat(), "timeZone": self._zone.key},
                "end": {"dateTime": end.isoformat(), "timeZone": self._zone.key},
            },
        )
        if made.get("id") != event_id or made.get("status") == "cancelled":
            raise Unsure(PROVIDER)

    async def remove(self, booking_id: str, version: str) -> None:
        if not version:
            raise Changed(PROVIDER)
        await self._http.change(
            PROVIDER,
            "DELETE",
            self._url(booking_id),
            headers={**self._headers, "If-Match": version},
            params={"sendUpdates": "none"},
        )


def is_free(bookings: list[Booking], start: datetime, end: datetime) -> bool:
    return not any(b["busy"] and b["start"] < end and b["end"] > start for b in bookings)


def whole_days(first: date, last: date, zone: ZoneInfo) -> tuple[datetime, datetime]:
    begin = datetime.combine(first, datetime.min.time(), zone)
    return begin, datetime.combine(last + timedelta(days=1), datetime.min.time(), zone)
