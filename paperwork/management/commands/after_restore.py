from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand

from connector.management.commands.remove_business import store_only_for_deleting
from paperwork.leaving import RemovalLog
from paperwork.restoring import after_restore
from server.settings import VALUES


class Command(BaseCommand):
    help = "Run once after a backup was put in place, before the app starts (deploy/restore.sh does it)."

    def handle(self, *args: Any, **options: Any) -> None:
        for line in after_restore(store_only_for_deleting(), RemovalLog(VALUES.files_dir), VALUES):
            self.stdout.write(line)
