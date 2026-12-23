from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand

from connector.management.commands.remove_business import store_only_for_deleting
from paperwork.leaving import RemovalLog, due_removals, remove_everything
from server.settings import VALUES


class Command(BaseCommand):
    help = "Remove every business whose waiting time after its owner's request is over. Table owner's account."

    def handle(self, *args: Any, **options: Any) -> None:
        for tenant in due_removals():
            remove_everything(tenant, store_only_for_deleting(), RemovalLog(VALUES.files_dir), really=True)
            self.stdout.write(f"removed {tenant}")
