"""Changes: stored exactly, approved by the owner, sent once, and checked by reading when in doubt."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from django.db import connection
from django.db.models import Case, Value, When
from django.utils import timezone

from paperwork import for_claude
from paperwork.records import Refused

from .accounts import Owner
from .connections import Connections
from .data import BOOKING_LOCK, REQUEST_LOCK, business, in_db, one_at_a_time, record
from .models import Action, Tenant
from .providers.google import is_free
from .providers.http import AlreadyThere, Changed, NotFound, ProviderProblem, Unsure
from .settings import Settings

log = logging.getLogger(__name__)
UNSURE_MESSAGE = "The answer got lost. It is being checked and will not be sent twice."


class NotPossible(Exception):
    """A clear reason why a request or decision cannot go ahead."""


def exact_hash(kind: str, payload: dict[str, Any]) -> str:
    text = json.dumps([kind, payload], sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()


def event_id(action_id: UUID) -> str:
    """Google accepts our own id and refuses a second event with the same one."""
    return "bc" + hashlib.sha256(action_id.bytes).hexdigest()


def when_text(start: datetime, end: datetime, zone: ZoneInfo) -> str:
    start, end = start.astimezone(zone), end.astimezone(zone)

    def clock(moment: datetime) -> str:
        return f"{moment:%I:%M %p}".lstrip("0")

    day = f"{start:%A} {start.day} {start:%B %Y}"
    finish = clock(end) if start.date() == end.date() else f"{end:%A} {end.day} {end:%B %Y}, {clock(end)}"
    return f"{day}, {clock(start)} to {finish} ({zone.key})"


def lines(kind: str, payload: dict[str, Any], zone: ZoneInfo) -> list[tuple[str, str]]:
    """Every detail that will be sent, in plain words, for the approval page."""
    if kind == "new_customer":
        rows = [
            ("First name", payload["first_name"]),
            ("Last name", payload["last_name"]),
            ("Email", payload["email"]),
            ("Phone", payload["phone"]),
            ("Added to", "Your own customer list" if payload.get("where") == "own" else ""),
        ]
        return [(name, value) for name, value in rows if value]
    if kind == "quote_draft":
        rows = [("Customer", payload["customer_name"]), ("About", payload["about"])]
        for number, line in enumerate(payload["lines"], 1):
            amount = f"{line['quantity']} {line['unit']}".strip()
            source = "" if line["item_id"] else " (not in your price list, needs your price)"
            rows.append((f"Line {number}", f"{amount} x {line['name']}{source}"))
        rows.append(("Prices", "From your price list"))
        rows.append(("Message to the customer", "None is sent. You check and issue the draft yourself."))
        return [(name, value) for name, value in rows if value]
    start, end = datetime.fromisoformat(payload["start"]), datetime.fromisoformat(payload["end"])
    rows = [("When", when_text(start, end, zone)), ("Title", payload["title"])]
    if kind == "booking":
        rows += [
            ("Customer", payload["customer_name"]),
            ("Customer email", payload["customer_email"]),
            ("Note", payload["note"]),
            ("Message to the customer", "None is sent"),
        ]
    return [(name, value) for name, value in rows if value]


def summary(kind: str, payload: dict[str, Any], zone: ZoneInfo) -> str:
    if kind == "new_customer":
        return f"Add customer {payload['first_name']} {payload['last_name']}".strip() + f" ({payload['email']})"
    if kind == "quote_draft":
        return f"Quote draft for {payload['customer_name']}: {payload['about'] or 'no title'}"
    when = when_text(datetime.fromisoformat(payload["start"]), datetime.fromisoformat(payload["end"]), zone)
    return f"{'Book' if kind == 'booking' else 'Cancel'} {payload['title']}: {when}"


def is_own(row: Action) -> bool:
    """Done in the business's own records here, not in another company's service."""
    return row.kind == "quote_draft" or (row.kind == "new_customer" and row.payload.get("where") == "own")


class Actions:
    def __init__(self, connections: Connections, settings: Settings) -> None:
        self._connections, self._settings = connections, settings
        self._running: set[asyncio.Task[None]] = set()

    # Requests from Claude

    def request(self, tenant: UUID, grant: UUID, kind: str, payload: dict[str, Any]) -> Action:
        """Store one exact action. Asking again for the same thing returns the same open action."""
        fingerprint = exact_hash(kind, payload)
        with business(tenant):
            one_at_a_time(tenant, REQUEST_LOCK)
            self._expire(tenant)
            same = Action.objects.filter(
                payload_hash=fingerprint, state__in=["waiting", "sending", "unsure"]
            ).first()
            if same:
                return same
            if Action.objects.filter(state="waiting").count() >= self._settings.max_waiting_requests:
                raise NotPossible(
                    "Too many requests are already waiting. The owner needs to decide on those first."
                )
            now = timezone.now()
            row = Action.objects.create(
                tenant_id=tenant,
                kind=kind,
                payload=payload,
                payload_hash=fingerprint,
                requested_by_id=grant,
                created_at=now,
                expires_at=now + timedelta(minutes=self._settings.approval_minutes),
            )
            record(
                tenant, "claude", f"Asked to: {row.get_kind_display().lower()}", "waiting", {"action": str(row.pk)}
            )
        return row

    def get(self, tenant: UUID, action_id: UUID) -> Action | None:
        with business(tenant):
            self._expire(tenant)
            return Action.objects.filter(pk=action_id).first()

    def latest(self, tenant: UUID, limit: int) -> list[Action]:
        """Waiting requests first, then the newest."""
        with business(tenant):
            self._expire(tenant)
            waiting_first = Case(When(state="waiting", then=Value(0)), default=Value(1))
            return list(Action.objects.order_by(waiting_first, "-created_at")[:limit])

    @staticmethod
    def _expire(tenant: UUID) -> None:
        now = timezone.now()
        for row in Action.objects.select_for_update().filter(state="waiting", expires_at__lte=now):
            Action.objects.filter(pk=row.pk, state="waiting").update(state="expired", finished_at=now)
            record(tenant, "system", row.get_kind_display(), "expired", {"action": str(row.pk)})

    # The owner's decision

    def refuse(self, owner: Owner, action_id: UUID, shown_hash: str) -> None:
        self._decide(owner, action_id, shown_hash, Action.State.REFUSED)

    async def approve(self, owner: Owner, action_id: UUID, shown_hash: str) -> None:
        """Mark it approved in the database first, then send it. A second click finds nothing to approve."""
        row = await in_db(self._decide, owner, action_id, shown_hash, Action.State.SENDING)
        # Finish the work even if the owner closes the page now.
        task = asyncio.create_task(self._send(owner.tenant_id, owner.zone, row))
        self._running.add(task)
        task.add_done_callback(self._running.discard)
        await asyncio.shield(task)

    def _decide(self, owner: Owner, action_id: UUID, shown_hash: str, state: Action.State) -> Action:
        refused = state == Action.State.REFUSED
        with business(owner.tenant_id):
            now = timezone.now()
            # One conditional update, so of many clicks at the same moment exactly one succeeds.
            decided = Action.objects.filter(
                pk=action_id, state="waiting", payload_hash=shown_hash, expires_at__gt=now
            ).update(
                state=state, decided_at=now, decided_by_id=owner.user_id, finished_at=now if refused else None
            )
            if decided != 1:
                raise NotPossible("This request has expired or was already decided. Nothing new was done.")
            row = Action.objects.get(pk=action_id)
            if exact_hash(row.kind, row.payload) != row.payload_hash:
                raise NotPossible("The stored request does not match what was shown. Nothing was done.")
            if row.kind == "booking" and not refused:
                self._keep_time_free(owner.tenant_id, row)
            outcome = "refused" if refused else "approved"
            record(owner.tenant_id, "owner", row.get_kind_display(), outcome, {"action": str(row.pk)})
        return row

    @staticmethod
    def _keep_time_free(tenant: UUID, row: Action) -> None:
        """Two approvals can never race for the same time: the second one has to wait for the first."""
        one_at_a_time(tenant, BOOKING_LOCK)
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT 1 FROM connector_action WHERE kind = 'booking' AND state IN ('sending', 'unsure') "
                "AND id <> %s AND (payload->>'start')::timestamptz < %s AND (payload->>'end')::timestamptz > %s",
                [row.pk, row.payload["end"], row.payload["start"]],
            )
            if cursor.fetchone():
                raise NotPossible("Another booking for this time is not finished yet. Look at that one first.")

    # Doing it, once

    async def _send(self, tenant: UUID, zone: ZoneInfo, row: Action) -> None:
        state, message, receipt = "failed", "", ""
        try:
            # Always over before the re-checker looks, so it never judges work that is still running.
            async with asyncio.timeout(self._settings.action_deadline):
                receipt = await self._perform(tenant, zone, row)
            state, message = "done", "Done."
        except Unsure:
            state, message = "unsure", UNSURE_MESSAGE
        except (NotPossible, ProviderProblem) as problem:
            message = str(problem)
        except Exception:
            log.exception("unexpected problem while doing action=%s", row.pk)
            state, message = "unsure", UNSURE_MESSAGE
        await in_db(self._finish, tenant, row, state, message, receipt)

    @staticmethod
    def _finish(tenant: UUID, row: Action, state: str, message: str, receipt: str) -> None:
        with business(tenant):
            open_row = Action.objects.filter(pk=row.pk, state__in=["sending", "unsure"]).exclude(state=state)
            finished = None if state == "unsure" else timezone.now()
            if open_row.update(state=state, message=message, receipt=receipt, finished_at=finished):
                outcome = "not sure" if state == "unsure" else state
                record(tenant, "system", row.get_kind_display(), outcome, {"action": str(row.pk)})

    async def _perform(self, tenant: UUID, zone: ZoneInfo, row: Action) -> str:
        payload = row.payload
        if is_own(row):
            work = for_claude.make_quote if row.kind == "quote_draft" else for_claude.add_customer
            try:
                return await in_db(work, tenant, row.pk, payload, self._settings)
            except Refused as reason:
                raise NotPossible(reason.words) from reason
        if row.kind == "new_customer":
            async with self._connections.hubspot(tenant) as hubspot:
                if await hubspot.by_email(payload["email"]):
                    raise NotPossible("A customer with this email already exists. Nothing was added.")
                try:
                    return await hubspot.add(
                        payload["first_name"], payload["last_name"], payload["email"], payload["phone"]
                    )
                except AlreadyThere:
                    raise NotPossible("A customer with this email already exists. Nothing was added.") from None

        async with self._connections.google(tenant, zone) as google:
            if google.calendar_id != payload["calendar_id"]:
                raise NotPossible("A different calendar is connected now. Please ask again.")
            if row.kind == "cancel_booking":
                try:
                    await google.remove(payload["booking_id"], payload["version"])
                except NotFound:
                    return str(payload["booking_id"])  # already gone, which is what was asked for
                except Changed:
                    raise NotPossible(
                        "This booking was changed after the request. Nothing was cancelled."
                    ) from None
                return str(payload["booking_id"])

            start, end = datetime.fromisoformat(payload["start"]), datetime.fromisoformat(payload["end"])
            if start <= datetime.now(UTC):
                raise NotPossible("This time has already passed. Nothing was booked.")
            bookings, complete = await google.between(start, end)
            if not complete or not is_free(bookings, start, end):
                raise NotPossible("This time is already taken. Nothing was booked.")
            new_id = event_id(row.pk)
            try:
                await google.add(new_id, payload["title"], start, end, payload["note"])
            except AlreadyThere:
                if await google.booking(new_id) is None:
                    raise Unsure("google") from None
            return new_id

    # Checking what is not certain

    async def _happened(self, tenant: UUID, zone: ZoneInfo, row: Action) -> str | None:
        payload = row.payload
        if is_own(row):
            return await in_db(for_claude.already_made, tenant, row.pk, row.kind)
        if row.kind == "new_customer":
            async with self._connections.hubspot(tenant) as hubspot:
                found = await hubspot.by_email(payload["email"])
            return found["customer_id"] if found else None
        async with self._connections.google(tenant, zone) as google:
            if google.calendar_id != payload["calendar_id"]:
                raise ProviderProblem(
                    "google", "A different calendar is connected now, so this cannot be checked."
                )
            if row.kind == "cancel_booking":
                return None if await google.booking(payload["booking_id"]) else str(payload["booking_id"])
            return event_id(row.pk) if await google.booking(event_id(row.pk)) else None

    async def check_again(self, tenant: UUID, zone: ZoneInfo, row: Action) -> None:
        """Settle an uncertain action by reading only."""
        try:
            receipt = await self._happened(tenant, zone, row)
        except ProviderProblem as problem:
            log.info("cannot check action=%s yet: %s", row.pk, type(problem).__name__)
            return
        if receipt:
            await in_db(self._finish, tenant, row, "done", "Done. Checked afterwards.", receipt)
        else:
            text = "It did not happen. Checked afterwards. You can ask for it again."
            await in_db(self._finish, tenant, row, "failed", text, "")

    def may_close(self, row: Action) -> bool:
        old = timezone.now() - timedelta(seconds=self._settings.stuck_after)
        return row.state == "unsure" and row.decided_at is not None and row.decided_at < old

    def close_by_owner(self, owner: Owner, action_id: UUID, happened: bool) -> None:
        """The way out when a change can no longer be checked, such as after the calendar was deleted."""
        old = timezone.now() - timedelta(seconds=self._settings.stuck_after)
        state = Action.State.DONE if happened else Action.State.FAILED
        with business(owner.tenant_id):
            rows = Action.objects.filter(pk=action_id, state="unsure", decided_at__lt=old)
            if not rows.update(
                state=state, message="Closed by the owner after looking.", finished_at=timezone.now()
            ):
                raise NotPossible("This request cannot be closed by hand now.")
            row = Action.objects.get(pk=action_id)
            record(
                owner.tenant_id,
                "owner",
                f"Closed: {row.get_kind_display().lower()}",
                state,
                {"action": str(row.pk)},
            )

    def _uncertain(self, tenant: UUID, *, everything: bool) -> list[Action]:
        old = timezone.now() - timedelta(seconds=self._settings.stuck_after)
        with business(tenant):
            self._expire(tenant)
            Action.objects.filter(state="sending", decided_at__lt=old).update(
                state="unsure", message=UNSURE_MESSAGE
            )
            rows = Action.objects.filter(state="unsure")
            return list(rows if everything else rows.filter(decided_at__lt=old))

    async def settle(self, *, everything: bool = False) -> None:
        """Move interrupted work to "not sure" and check uncertain work. Runs at start and every few seconds."""
        for tenant in await in_db(lambda: list(Tenant.objects.all())):
            for row in await in_db(self._uncertain, tenant.pk, everything=everything):
                try:
                    await self.check_again(tenant.pk, ZoneInfo(tenant.timezone), row)
                except Exception:  # one broken connection must not stop the checks for everybody else
                    log.exception("could not check action=%s", row.pk)

    async def close(self) -> None:
        if self._running:
            await asyncio.wait(self._running, timeout=self._settings.provider_deadline)
