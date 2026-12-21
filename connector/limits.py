"""Request limits kept in memory. They reset on restart and count for one app process only."""

from __future__ import annotations

import time
from collections import OrderedDict

WINDOW = 60.0
MAX_KEYS = 20_000


class Limits:
    def __init__(self) -> None:
        self._seen: OrderedDict[tuple[str, str], tuple[float, float]] = OrderedDict()

    def allow(self, group: str, who: str, per_minute: int) -> bool:
        """A bucket that holds `per_minute` requests and refills evenly over a minute."""
        allowed, left, now = self._look(group, who, per_minute)
        self._seen.pop((group, who), None)
        self._seen[group, who] = (left - 1 if allowed else left, now)
        self.forget()
        while len(self._seen) > MAX_KEYS:
            self._seen.popitem(last=False)
        return allowed

    def forget(self) -> None:
        """Drop everybody unseen for a minute; their bucket is full again, so nothing is lost."""
        oldest = time.monotonic() - WINDOW
        while self._seen and next(iter(self._seen.values()))[1] < oldest:
            self._seen.popitem(last=False)

    def used_up(self, group: str, who: str, per_minute: int) -> bool:
        """Only look; used where just the refused requests are counted."""
        return not self._look(group, who, per_minute)[0]

    def _look(self, group: str, who: str, per_minute: int) -> tuple[bool, float, float]:
        now = time.monotonic()
        left, last = self._seen.get((group, who), (float(per_minute), now))
        left = min(float(per_minute), left + (now - last) * per_minute / WINDOW)
        return left >= 1, left, now
