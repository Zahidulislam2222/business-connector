from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from api.access import AppAccess
from connector.accounts import Accounts
from connector.crypto import Box
from connector.data import business, record
from connector.models import User
from server.settings import VALUES


class Command(BaseCommand):
    help = (
        "For an owner who lost a phone. --end stops all access at once. --code checks a recovery code and gives a"
        " new sign-in link. --contact shows the second contact, to check that it is really the owner."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--email", required=True)
        parser.add_argument("--end", action="store_true")
        parser.add_argument("--code")
        parser.add_argument("--contact", action="store_true")

    def handle(self, *args: Any, **options: Any) -> None:
        box = Box(VALUES.encryption_keys.get_secret_value())
        apps = AppAccess(box, VALUES)
        user = User.objects.select_related("tenant").filter(email=options["email"].strip().lower()).first()
        if user is None:
            raise CommandError("There is no owner with this email.")
        if options["end"]:
            apps.end_everything(user)
            self.stdout.write("All devices, Claude and web sign-ins of this owner have ended.")
        if options["contact"]:
            found = apps.second_contact(user.pk)
            with business(user.tenant_id):
                record(user.tenant_id, "system", "Support looked at your second contact", "done")
            if found is None:
                self.stdout.write(
                    "No second contact was set. An email from the phone's own mailbox proves nothing."
                )
            else:
                self.stdout.write(f"Second contact: {found[0]} (set on {found[1]:%d %b %Y})")
                self.stdout.write("Ask there first. A contact that was set very lately deserves doubt.")
        if options["code"]:
            if not apps.use_recovery_code(user, options["code"]):
                raise CommandError("This code is not right or was already used.")
            apps.end_everything(user)
            token = Accounts(box, VALUES).invite(user.tenant.name, user.email, user.tenant.timezone)
            self.stdout.write("The code is right and is used up now. All earlier access has ended. New link:")
            self.stdout.write(f"{VALUES.public_url}/welcome/{token}")
