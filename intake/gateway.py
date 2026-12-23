"""The only way to an AI company: limits for each business, one spending cap for all, a pause, an off switch.

Before each call the highest possible cost is set aside while the month's row is locked, so the cap also holds
when calls run at the same moment. A call that never reports back counts as spent in full.
"""

from __future__ import annotations

import math
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date, timedelta
from uuid import UUID

from django.db.models import F, Sum
from django.utils import timezone

from connector.data import business, in_db
from connector.settings import Settings
from paperwork.models import Profile

from .models import AiSwitch, AiUse, SetAside, SpendMonth

MICRO = 1_000_000


class Paused(Exception):
    """No call was made. The code says why, and the owner can work by hand."""


class CallFailed(Exception):
    """The company did not answer well. `again` says whether one more try can help."""

    def __init__(self, reason: str, *, again: bool = True, spent: int | None = None) -> None:
        super().__init__(reason)
        self.again, self.spent = again, spent


@dataclass(frozen=True)
class Answer[T]:
    value: T
    microdollars: int


def month_of(day: date) -> date:
    return day.replace(day=1)


class Gateway:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._failed: dict[str, int] = defaultdict(int)
        self._closed_until: dict[str, float] = {}

    def why_not(self, tenant: UUID) -> str:
        """A code when AI cannot be used by this business now, otherwise an empty text."""
        settings = self._settings
        if not settings.ai_on or AiSwitch.objects.filter(on=False).exists():
            return "ai_off"
        if not settings.anthropic_key.get_secret_value():
            return "ai_not_set_up"
        with business(tenant):
            profile = Profile.objects.filter(tenant_id=tenant).first()
        if profile is None or profile.ai_agreed_at is None:
            return "ai_not_agreed"
        return "" if profile.ai_on else "ai_switched_off"

    def _reserve(self, tenant: UUID, worst: int, seconds: int) -> UUID:
        settings, now = self._settings, timezone.now()
        reason = self.why_not(tenant)
        if reason:
            raise Paused(reason)
        today = now.date()
        with business(tenant):
            AiUse.objects.bulk_create([AiUse(tenant_id=tenant, day=today)], ignore_conflicts=True)
            use = AiUse.objects.select_for_update().get(day=today)
            in_month = AiUse.objects.filter(day__gte=month_of(today)).aggregate(n=Sum("calls"))["n"] or 0
            if use.calls >= settings.ai_calls_per_day or use.seconds + seconds > settings.ai_seconds_per_day:
                raise Paused("daily_limit")
            if in_month >= settings.ai_calls_per_month:
                raise Paused("monthly_limit")
            SpendMonth.objects.bulk_create([SpendMonth(month=month_of(today))], ignore_conflicts=True)
            month = SpendMonth.objects.select_for_update().get(month=month_of(today))
            for lost in SetAside.objects.filter(month=month, ends_at__lt=now):
                month.microdollars += lost.microdollars
                lost.delete()
            waiting = SetAside.objects.filter(month=month).aggregate(n=Sum("microdollars"))["n"] or 0
            month.save()
            over = month.microdollars + waiting + worst > round(settings.ai_dollars_per_month * MICRO)
            if not over:
                ends = now + timedelta(seconds=settings.ai_timeout * 2)
                kept = SetAside.objects.create(month=month, microdollars=worst, ends_at=ends)
                use.calls, use.seconds = use.calls + 1, use.seconds + seconds
                use.save()
        if over:
            raise Paused("budget")
        return kept.pk

    def _settle(self, tenant: UUID, kept: UUID, worst: int, real: int | None) -> None:
        cost = worst if real is None else real
        with business(tenant):
            # The same order of locks as in _reserve: the business's row, then the month.
            AiUse.objects.filter(day=timezone.now().date()).update(microdollars=F("microdollars") + cost)
            row = SetAside.objects.filter(pk=kept).first()
            if row is None:
                return  # it took so long that it was already counted in full
            SpendMonth.objects.select_for_update().get(pk=row.month_id)
            if SetAside.objects.filter(pk=kept).delete()[0]:
                SpendMonth.objects.filter(pk=row.month_id).update(microdollars=F("microdollars") + cost)

    async def call[T](
        self,
        tenant: UUID,
        company: str,
        worst_dollars: float,
        run: Callable[[], Awaitable[Answer[T]]],
        *,
        seconds: int = 0,
    ) -> T:
        """One call with at most one more try. Every try sets its own money aside."""
        worst = math.ceil(worst_dollars * MICRO)
        for attempt in (1, 2):
            if self._closed_until.get(company, 0) > time.monotonic():
                raise Paused("provider_paused")
            kept = await in_db(self._reserve, tenant, worst, seconds)
            real: int | None = None
            try:
                answer = await run()
                real = answer.microdollars
            except CallFailed as problem:
                real = problem.spent
                self._failed[company] += 1
                if self._failed[company] >= self._settings.ai_failures_before_pause:
                    self._closed_until[company] = time.monotonic() + self._settings.ai_pause_seconds
                    self._failed[company] = 0
                if attempt == 2 or not problem.again:
                    raise
            else:
                self._failed[company] = 0
                return answer.value
            finally:
                await in_db(self._settle, tenant, kept, worst, real)
        raise AssertionError("unreachable")


def spending(settings: Settings) -> dict[str, float | bool]:
    """For the operator: this month's cost against the cap."""
    month = SpendMonth.objects.filter(month=month_of(timezone.now().date())).first()
    waiting = SetAside.objects.aggregate(n=Sum("microdollars"))["n"] or 0
    spent = ((month.microdollars if month else 0) + waiting) / MICRO
    return {
        "spent_dollars": round(spent, 4),
        "cap_dollars": settings.ai_dollars_per_month,
        "warn": spent >= settings.ai_dollars_per_month * settings.ai_warn_at,
        "on": settings.ai_on and not AiSwitch.objects.filter(on=False).exists(),
    }
