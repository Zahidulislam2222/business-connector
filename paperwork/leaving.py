"""Records that were removed: purging after a set time, the removal log, and removing a whole business.

The removal log is a small file beside the stored files, outside the database, because a restore would forget
what was removed after the backup. It holds ids, kinds and times, never content.
"""

from __future__ import annotations

import contextlib
import json
import sys
import threading
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

from django.db.models import Max
from django.utils import timezone

from connector.accounts import Owner
from connector.data import SYNC_LOCK, business, one_at_a_time, record
from connector.models import ClaudeToken, Grant, Tenant, User
from connector.settings import Settings
from intake.files import Store
from intake.jobs import add_job
from intake.models import Capture, File

from .models import (
    CommandKey,
    Customer,
    Document,
    DocumentLine,
    Message,
    PriceItem,
    PurgedId,
    RemovalRequest,
    SyncState,
    TaxRate,
)

_log_lock = threading.Lock()


@contextlib.contextmanager
def only_me(folder: Path) -> Iterator[None]:
    """One writer at a time, also when the daily removal runs in a container beside the app."""
    with _log_lock:
        folder.mkdir(parents=True, exist_ok=True)
        with open(folder / "removals.lock", "a", encoding="utf-8") as lock:
            if sys.platform != "win32":  # on Windows it only runs for development, in one process
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX)
            yield


class RemovalLog:
    def __init__(self, folder: Path) -> None:
        self._path = folder / "removals.log"

    def add(self, tenant: UUID, kind: str, target: UUID) -> None:
        line = json.dumps(
            {"at": timezone.now().isoformat(), "tenant": str(tenant), "kind": kind, "id": str(target)}
        )
        with only_me(self._path.parent), open(self._path, "a", encoding="utf-8") as out:
            out.write(line + "\n")

    def lines(self) -> list[dict[str, Any]]:
        if not self._path.exists():
            return []
        found = []
        for line in self._path.read_text(encoding="utf-8").splitlines():
            try:
                found.append(json.loads(line))
            except ValueError:
                continue  # a line cut off by a crash; its job writes it again
        return found

    def trim(self, days: int) -> None:
        """Older lines go. By then no backup from before the removal exists any more."""
        limit = timezone.now() - timedelta(days=days)
        with only_me(self._path.parent):
            lines = self.lines()
            kept = [line for line in lines if datetime.fromisoformat(line["at"]) > limit]
            if len(kept) < len(lines):
                part = self._path.with_suffix(".part")
                part.write_text("".join(json.dumps(line) + "\n" for line in kept), encoding="utf-8")
                part.replace(self._path)


def purge(tenant: UUID, settings: Settings) -> None:
    """Take out what was marked as removed long enough ago. Only the bare ids stay, for a year."""
    now = timezone.now()
    limit = now - timedelta(days=settings.purge_removed_days)
    with business(tenant):
        one_at_a_time(tenant, SYNC_LOCK)
        newest = 0

        def take(rows: Any) -> None:
            nonlocal newest
            rows = rows.filter(removed_at__lt=limit)
            ids = list(rows.values_list("pk", flat=True)[:1000])
            if not ids:
                return
            table = rows.model._default_manager.filter(pk__in=ids)
            newest = max(newest, table.aggregate(n=Max("change"))["n"])
            if rows.model is Document:
                DocumentLine.objects.filter(document_id__in=ids).delete()
            PurgedId.objects.bulk_create(
                [PurgedId(tenant_id=tenant, record=record_id) for record_id in ids], ignore_conflicts=True
            )
            table.delete()

        take(Document.objects.filter(state="draft"))
        take(Capture.objects.all())
        take(Message.objects.all())
        take(PriceItem.objects.all())
        take(TaxRate.objects.exclude(pk__in=PriceItem.objects.exclude(tax_rate=None).values("tax_rate_id")))
        used = Document.objects.filter(state="draft").exclude(customer_id=None).values("customer_id")
        take(Customer.objects.exclude(pk__in=used))
        if newest:
            SyncState.objects.filter(tenant_id=tenant, oldest_cursor__lt=newest).update(oldest_cursor=newest)
        CommandKey.objects.filter(at__lt=now - timedelta(days=settings.command_key_days)).delete()
        PurgedId.objects.filter(at__lt=now - timedelta(days=settings.purged_id_days)).delete()


# Removing the whole business


def end_all_access(user_id: UUID, *, keep_web: bool = False) -> None:
    """Every device, app token, Claude connection and web session of this owner ends now."""
    from django.db.models import F

    from api.models import AppCode, AppRequest, AppToken, Device

    now = timezone.now()
    AppToken.objects.filter(device__user_id=user_id).delete()
    AppCode.objects.filter(device__user_id=user_id).delete()
    AppRequest.objects.filter(user_id=user_id).delete()  # password typed, "Allow" not pressed yet
    Device.objects.filter(user_id=user_id, removed_at=None).update(removed_at=now)
    ClaudeToken.objects.filter(grant__user_id=user_id).delete()
    Grant.objects.filter(user_id=user_id, revoked_at=None).update(revoked_at=now)
    if not keep_web:
        User.objects.filter(pk=user_id).update(session_epoch=F("session_epoch") + 1)


def everything_of(tenant: UUID) -> list[Any]:
    """All rows about one business, in every table. A test compares this list with the tables that exist."""
    from api import models as api
    from connector import models as connector
    from intake import models as intake

    from . import models as paperwork

    mine = [
        *(
            paperwork.DocumentLine,
            paperwork.Message,
            paperwork.RestoreCheck,
            paperwork.Document,
            paperwork.Customer,
        ),
        *(
            paperwork.PriceItem,
            paperwork.TaxRate,
            paperwork.Profile,
            paperwork.NumberCounter,
            paperwork.CommandKey,
        ),
        *(paperwork.PurgedId, paperwork.SyncState, paperwork.RemovalRequest),
        *(intake.File, intake.Capture, intake.AiUse, intake.Job),
        *(connector.Activity, connector.Action, connector.BookingCalendar, connector.Connection),
    ]
    clients = list(Grant.objects.filter(tenant_id=tenant).values_list("client_id", flat=True))
    shared = Grant.objects.exclude(tenant_id=tenant).values("client_id")
    return [
        *(table._default_manager.filter(tenant_id=tenant) for table in mine),
        api.AppToken.objects.filter(device__tenant_id=tenant),
        api.AppCode.objects.filter(device__tenant_id=tenant),
        api.Device.objects.filter(tenant_id=tenant),
        api.AppRequest.objects.filter(user__tenant_id=tenant),
        api.RecoveryCode.objects.filter(user__tenant_id=tenant),
        api.SecondContact.objects.filter(user__tenant_id=tenant),
        ClaudeToken.objects.filter(grant__tenant_id=tenant),
        connector.ClaudeCode.objects.filter(grant__tenant_id=tenant),
        Grant.objects.filter(tenant_id=tenant),
        connector.Invite.objects.filter(user__tenant_id=tenant),
        User.objects.filter(tenant_id=tenant),
        connector.Tenant.objects.filter(pk=tenant),
        connector.ClaudeClient.objects.filter(pk__in=clients).exclude(pk__in=shared),
    ]


def remove_everything(tenant: UUID, store: Store, log: RemovalLog, *, really: bool) -> dict[str, int]:
    """Needs the table owner's database account: the app's own account may not delete issued documents or the
    activity list. Rows first, in one transaction, then the files."""
    counts = {}
    with business(tenant):
        names = list(File.objects.filter(tenant_id=tenant).values_list("stored_as", flat=True))
        for rows in everything_of(tenant):
            counts[rows.model.__name__] = rows.count()
            if really:
                # The keys between these tables are checked at the end of the transaction, so the order is free.
                rows._raw_delete(rows.db)
        if really:
            # Before the commit: if the app stops in between, the removal is repeated and never forgotten.
            log.add(tenant, "business", tenant)
    if really:
        for name in names:
            store.delete(name)
    return counts


def due_removals() -> list[UUID]:
    found = []
    for tenant in Tenant.objects.values_list("pk", flat=True):
        with business(tenant):
            row = open_request(tenant)
            if row is not None and row.due_at <= timezone.now():
                found.append(tenant)
    return found


def open_request(tenant: UUID) -> RemovalRequest | None:
    return RemovalRequest.objects.filter(tenant_id=tenant, cancelled_at=None).first()


def ask_removal(owner: Owner, settings: Settings) -> RemovalRequest:
    """The page has just checked password and code again. All access ends now; the records go when it is due."""
    with business(owner.tenant_id):
        one_at_a_time(owner.tenant_id, SYNC_LOCK)
        found = open_request(owner.tenant_id)
        if found is not None:
            return found
        due = timezone.now() + timedelta(days=settings.removal_wait_days)
        row = RemovalRequest.objects.create(tenant_id=owner.tenant_id, asked_by_id=owner.user_id, due_at=due)
        end_all_access(owner.user_id)
        record(owner.tenant_id, "owner", "Asked to remove this business", "waiting")
        add_job(owner.tenant_id, "log", row.pk, "removal_asked")
    return row


def cancel_removal(owner: Owner) -> None:
    with business(owner.tenant_id):
        row = open_request(owner.tenant_id)
        if row is not None:
            row.cancelled_at = timezone.now()
            row.save(update_fields=["cancelled_at"])
            record(owner.tenant_id, "owner", "Cancelled the removal of this business", "done")
            add_job(owner.tenant_id, "log", row.pk, "removal_cancelled")
