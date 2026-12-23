from __future__ import annotations

import json
from typing import Any

from django.core.management.base import BaseCommand

from connector.data import business
from connector.models import Tenant
from intake.gateway import spending
from intake.jobs import job_figures
from paperwork.leaving import open_request
from server.settings import VALUES


class Command(BaseCommand):
    help = "Counts for the operator and for alarms: jobs, AI cost, removals that wait. No content, no names."

    def handle(self, *args: Any, **options: Any) -> None:
        leaving = 0
        for tenant in Tenant.objects.values_list("pk", flat=True):
            with business(tenant):
                leaving += open_request(tenant) is not None
        figures = {"jobs": job_figures(), "ai": spending(VALUES), "removals_waiting": leaving}
        self.stdout.write(json.dumps(figures))
