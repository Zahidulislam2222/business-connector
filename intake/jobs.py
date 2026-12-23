"""Slow work, stored in the database next to the record that needs it, and done by a loop inside the app.

A crash loses nothing: the job is written in the same transaction as its record, and a job that stopped half way
is taken again. No job holds a database connection while it waits for another company.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import logging
import threading
from collections.abc import Awaitable, Callable
from datetime import timedelta
from uuid import UUID

from django.db import DatabaseError, transaction
from django.db.models import Q
from django.utils import timezone

from connector.data import in_db
from connector.settings import Settings

from .models import Job

log = logging.getLogger("connector.jobs")
AI_KINDS = ("capture", "message")
END_PAUSES = (0.2, 2.0, 10.0)
NEVER_GIVEN_UP = (
    "log",
    "forget",
)  # a removal that is not written down, or a file that stays, must not be forgotten
PAUSE_MAX = timedelta(hours=1)
_wake: Callable[[], object] | None = None
_lock = threading.Lock()


class Later(Exception):
    """This cannot be done now. It is tried again, up to the set number of tries."""


class Never(Exception):
    """Trying again would not help."""


def add_job(tenant: UUID, kind: str, target: UUID, word: str = "") -> None:
    """Runs inside the transaction of the record. An unfinished job for the same thing is enough."""
    Job.objects.bulk_create(
        [Job(tenant_id=tenant, kind=kind, target=target, word=word)],
        ignore_conflicts=True,
    )
    transaction.on_commit(wake)


def wake() -> None:
    with _lock:
        if _wake is not None:
            _wake()


class Runner:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self.work: dict[str, Callable[[Job], Awaitable[None]]] = {}
        self.gave_up: dict[str, Callable[[Job, str], Awaitable[None]]] = {}
        self._running: dict[int, tuple[asyncio.Task[None], Job]] = {}
        self._event = asyncio.Event()

    @transaction.atomic
    def _take(self, busy: list[UUID], ai_full: bool, pdf_full: bool) -> Job | None:
        now = timezone.now()
        stuck = now - timedelta(seconds=self._settings.job_stuck_seconds)
        free = Q(state="waiting", next_try__lte=now) | Q(state="running", started_at__lt=stuck)
        rows = Job.objects.select_for_update(skip_locked=True).filter(free)
        # One AI job for each business at a time, so one busy business waits its turn.
        rows = rows.exclude(kind__in=AI_KINDS) if ai_full else rows.exclude(kind__in=AI_KINDS, tenant_id__in=busy)
        if pdf_full:
            rows = rows.exclude(kind="pdf")
        row = rows.order_by("next_try", "id").first()
        if row:
            row.state, row.started_at, row.tries = "running", now, row.tries + 1
            row.save(update_fields=["state", "started_at", "tries"])
        return row

    def _finish(self, row: Job, problem: str, again: bool) -> bool:
        """True when the job is over for good without success."""
        mine = Job.objects.filter(pk=row.pk, state="running", tries=row.tries)
        if not problem:
            mine.update(state="done", problem="")
            return False
        if again and (row.tries < self._settings.job_tries or row.kind in NEVER_GIVEN_UP):
            pause = min(
                timedelta(seconds=self._settings.job_retry_seconds * 3 ** min(row.tries - 1, 9)), PAUSE_MAX
            )
            mine.update(state="waiting", next_try=timezone.now() + pause, problem=problem[:60])
            return False
        return bool(mine.update(state="failed", problem=problem[:60]))

    async def _do(self, row: Job) -> None:
        problem, again = "", True
        try:
            if row.tries > self._settings.job_tries and row.kind not in NEVER_GIVEN_UP:
                raise Never("stopped")  # the app stopped each time this ran, so it is not tried for ever
            async with asyncio.timeout(self._settings.job_stuck_seconds - 30):
                await self.work[row.kind](row)
        except Later as reason:
            problem = str(reason) or "later"
        except Never as reason:
            problem, again = str(reason) or "never", False
        except Exception as reason:
            log.exception("job failed kind=%s id=%s", row.kind, row.pk)
            problem = type(reason).__name__
        if await self._save_end(row, problem, again):
            log.warning("job gave up kind=%s id=%s problem=%s", row.kind, row.pk, problem[:60])
            if row.kind in self.gave_up:
                await self.gave_up[row.kind](row, problem)

    async def _save_end(self, row: Job, problem: str, again: bool) -> bool:
        """The work is done, so a short trouble with the database must not leave the job looking unfinished."""
        for pause in END_PAUSES:
            try:
                return bool(await in_db(self._finish, row, problem, again))
            except Exception as reason:
                log.warning("the end of a job was not saved id=%s problem=%s", row.pk, type(reason).__name__)
                await asyncio.sleep(pause)
        return bool(await in_db(self._finish, row, problem, again))

    def _take_over(self) -> int:
        """At the start of the app nothing can be running yet: these jobs belong to the process that stopped. One
        that was tried too often may be what stopped it, so that one waits until it counts as stuck."""
        left = Job.objects.filter(state="running", tries__lt=self._settings.job_tries)
        return left.update(state="waiting", next_try=timezone.now())

    async def once(self) -> int:
        """Start everything that may start now. Returns how many jobs were started."""
        started = 0
        while True:
            jobs = [job for _, job in self._running.values()]
            ai = [job.tenant_id for job in jobs if job.kind in AI_KINDS]
            pdf = any(job.kind == "pdf" for job in jobs)
            row = await in_db(self._take, ai, len(ai) >= self._settings.jobs_at_once, pdf)
            if row is None:
                return started
            started += 1
            task = asyncio.create_task(self._do(row))
            self._running[row.pk] = (task, row)
            task.add_done_callback(functools.partial(self._over, row.pk))

    def _over(self, job_id: int, task: asyncio.Task[None]) -> None:
        self._running.pop(job_id, None)
        self._event.set()
        if not task.cancelled() and (problem := task.exception()) is not None:
            log.error("a job ended without a result id=%s problem=%s", job_id, type(problem).__name__)

    async def idle(self) -> None:
        """For tests: until nothing is running or ready to run, also when the loop took it a moment ago."""
        while await self.once() or self._running or await in_db(self._any_now):
            if self._running:
                await asyncio.wait([task for task, _ in self._running.values()])
            else:
                await asyncio.sleep(0.02)

    @staticmethod
    def _any_now() -> bool:
        ready = Q(state="waiting", next_try__lte=timezone.now()) | Q(state="running")
        return Job.objects.filter(ready).exists()

    async def loop(self) -> None:
        global _wake
        here = asyncio.get_running_loop()
        with _lock:
            _wake = functools.partial(here.call_soon_threadsafe, self._event.set)
        try:
            with contextlib.suppress(DatabaseError):  # they are taken again later in any case
                await in_db(self._take_over)
            while True:
                self._event.clear()
                try:
                    await self.once()
                except Exception:
                    log.exception("the job loop had a problem; it goes on")
                with contextlib.suppress(TimeoutError):
                    async with asyncio.timeout(self._settings.job_poll_seconds):
                        await self._event.wait()
        finally:
            with _lock:
                _wake = None

    async def close(self) -> None:
        if self._running:
            await asyncio.wait([task for task, _ in self._running.values()], timeout=25)


def tidy_jobs(settings: Settings) -> None:
    now = timezone.now()
    Job.objects.filter(state="done", created_at__lt=now - timedelta(days=settings.jobs_done_days)).delete()
    Job.objects.filter(state="failed", created_at__lt=now - timedelta(days=settings.jobs_failed_days)).delete()


def job_figures() -> dict[str, int]:
    """For the operator's page and alarms: counts and ages only."""
    now = timezone.now()
    open_jobs = Job.objects.filter(state__in=["waiting", "running"])
    oldest = open_jobs.filter(next_try__lte=now).order_by("created_at").first()
    return {
        "waiting": open_jobs.count(),
        "oldest_seconds": int((now - oldest.created_at).total_seconds()) if oldest else 0,
        "still_failing": open_jobs.filter(tries__gt=1).count(),
        "failed_last_day": Job.objects.filter(state="failed", created_at__gt=now - timedelta(days=1)).count(),
    }
