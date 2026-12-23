from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import DatabaseError

from connector.crypto import Box
from connector.models import User
from intake.files import Store
from paperwork.leaving import RemovalLog, remove_everything
from server.settings import VALUES


def store_only_for_deleting() -> Store:
    """The table owner's container has no encryption keys, and deleting a file needs none."""
    keys = VALUES.encryption_keys.get_secret_value()
    return Store(Box(keys) if keys else None, VALUES)  # type: ignore[arg-type]


class Command(BaseCommand):
    help = (
        "Remove a business and everything kept about it, for example when its owner asks. Needs the table"
        " owner's database account; the app's own account may not remove the activity list."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--email", required=True, help="of the owner")
        parser.add_argument("--confirm", action="store_true", help="really remove; without it, only count")

    def handle(self, *args: Any, **options: Any) -> None:
        user = User.objects.filter(email=options["email"].strip().lower()).first()
        if user is None:
            raise CommandError("There is no owner with this email.")
        log = RemovalLog(VALUES.files_dir)
        try:
            counts = remove_everything(user.tenant_id, store_only_for_deleting(), log, really=options["confirm"])
        except DatabaseError as problem:
            raise CommandError("Use the table owner's database account. Nothing was removed.") from problem
        for name, count in counts.items():
            self.stdout.write(f"{name}: {count}")
        if options["confirm"]:
            self.stdout.write("Removed. Sign-in sessions stop working now and are deleted within hours.")
            self.stdout.write("Backups lose it within 14 days. A restore repeats this removal by itself.")
            self.stdout.write("Bookings and customers stay in the owner's own Google and HubSpot accounts.")
        else:
            self.stdout.write("Nothing was removed. Add --confirm to remove all of this.")
