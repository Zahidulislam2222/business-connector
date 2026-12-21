from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import ProgrammingError

from connector.data import business
from connector.models import (
    Action,
    Activity,
    BookingCalendar,
    ClaudeClient,
    ClaudeCode,
    ClaudeToken,
    Connection,
    Grant,
    Invite,
    Tenant,
    User,
)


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
        tenant = user.tenant_id
        clients = list(Grant.objects.filter(tenant_id=tenant).values_list("client_id", flat=True))
        everything = [
            Activity.objects.filter(tenant_id=tenant),
            Action.objects.filter(tenant_id=tenant),
            BookingCalendar.objects.filter(tenant_id=tenant),
            Connection.objects.filter(tenant_id=tenant),
            ClaudeToken.objects.filter(grant__tenant_id=tenant),
            ClaudeCode.objects.filter(grant__tenant_id=tenant),
            Grant.objects.filter(tenant_id=tenant),
            Invite.objects.filter(user__tenant_id=tenant),
            User.objects.filter(tenant_id=tenant),
            Tenant.objects.filter(pk=tenant),
            ClaudeClient.objects.filter(pk__in=clients).exclude(
                pk__in=Grant.objects.exclude(tenant_id=tenant).values("client_id")
            ),
        ]
        with business(tenant):
            for rows in everything:
                self.stdout.write(f"{rows.model.__name__}: {rows.count()}")
                if options["confirm"]:
                    try:
                        rows.delete()
                    except ProgrammingError as problem:
                        raise CommandError(
                            "Use the table owner's database account. Nothing was removed."
                        ) from problem
        if options["confirm"]:
            self.stdout.write("Removed. Sign-in sessions stop working now and are deleted within hours.")
            self.stdout.write("Backups lose it within 14 days. After a restore, run this again.")
            self.stdout.write("Bookings and customers stay in the owner's own Google and HubSpot accounts.")
        else:
            self.stdout.write("Nothing was removed. Add --confirm to remove all of this.")
