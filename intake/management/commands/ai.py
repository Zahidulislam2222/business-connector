from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandParser
from django.utils import timezone

from intake.gateway import MICRO, month_of, spending
from intake.models import AiSwitch, SpendMonth
from server.settings import VALUES


class Command(BaseCommand):
    help = "Switch AI off or on for everybody, or set what this month really cost (from the companies' bills)."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("what", choices=["show", "on", "off", "spent"])
        parser.add_argument("dollars", nargs="?", type=float)

    def handle(self, *args: Any, **options: Any) -> None:
        what, now = options["what"], timezone.now()
        if what in ("on", "off"):
            AiSwitch.objects.update_or_create(pk=1, defaults={"on": what == "on", "changed_at": now})
        if what == "spent" and options["dollars"] is not None:
            values = {"microdollars": round(options["dollars"] * MICRO)}
            SpendMonth.objects.update_or_create(month=month_of(now.date()), defaults=values)
        for name, value in spending(VALUES).items():
            self.stdout.write(f"{name}: {value}")
