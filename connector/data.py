"""Small database helpers. Business tables can only be used inside `business(tenant)`; Postgres enforces it."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any
from uuid import UUID

from asgiref.sync import sync_to_async
from django.db import connection, transaction
from django.db.migrations.executor import MigrationExecutor

from .models import Activity

REQUEST_LOCK, BOOKING_LOCK, SYNC_LOCK = 1, 2, 3  # always taken in this order


@contextmanager
def business(tenant: UUID) -> Iterator[None]:
    """One transaction in which only this business's rows exist."""
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SELECT set_config('app.tenant', %s, true)", [str(tenant)])
        yield


def one_at_a_time(tenant: UUID, lock: int) -> None:
    """Until the end of this transaction, no other request of this business gets past this line."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, %s))", [str(tenant), lock])


async def in_db[**P, R](work: Callable[P, R], *args: P.args, **kwargs: P.kwargs) -> R:
    """Run database code in a thread and give the connection back afterwards."""

    def run() -> R:
        try:
            return work(*args, **kwargs)
        finally:
            connection.close()

    return await sync_to_async(run, thread_sensitive=False)()


def record(tenant: UUID, actor: str, action: str, outcome: str, detail: dict[str, Any] | None = None) -> None:
    Activity.objects.create(tenant_id=tenant, actor=actor, action=action, outcome=outcome, detail=detail or {})


def ready() -> bool:
    """The database answers and has every table this release needs."""
    executor = MigrationExecutor(connection)
    return not executor.migration_plan(executor.loader.graph.leaf_nodes())
