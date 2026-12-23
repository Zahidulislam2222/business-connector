from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from api.models import SecondContact
from connector.crypto import Box, CannotOpen
from connector.data import business
from connector.models import ClaudeClient, Connection, Invite, Tenant, User
from intake.models import File
from server.settings import VALUES


class Command(BaseCommand):
    help = "Seal everything again with the first key in BC_ENCRYPTION_KEYS, so that older keys can be removed."

    def handle(self, *args: Any, **options: Any) -> None:
        box = Box(VALUES.encryption_keys.get_secret_value())
        count, failed = 0, list[str]()

        def again(row: Any, field: str, place: str) -> None:
            nonlocal count
            try:
                value = box.open(bytes(getattr(row, field)), place)
            except CannotOpen as problem:
                failed.append(f"{type(row).__name__} {row.pk}: {problem}")
                return
            setattr(row, field, box.seal(value, place))
            row.save(update_fields=[field])
            count += 1

        with transaction.atomic():
            for user in User.objects.select_for_update().exclude(totp_sealed=None):
                again(user, "totp_sealed", f"totp:{user.pk}")
            for invite in Invite.objects.select_for_update():
                again(invite, "totp_sealed", f"totp:{invite.user_id}")
            for client in ClaudeClient.objects.select_for_update():
                again(client, "sealed", f"client:{client.pk}")
            for contact in SecondContact.objects.select_for_update():
                again(contact, "sealed", f"contact:{contact.pk}")
        for tenant in Tenant.objects.all():
            with business(tenant.pk):
                for row in Connection.objects.select_for_update():
                    again(row, "sealed", f"{tenant.pk}:{row.provider}")
            with business(tenant.pk):
                # A file whose content is gone needs no key any more.
                for file in File.objects.select_for_update().filter(gone_at=None):
                    again(file, "key_sealed", f"file:{tenant.pk}:{file.pk}")
        self.stdout.write(f"{count} values are sealed with the first key now")
        if failed:
            raise CommandError("Keep the old keys. These could not be opened: " + "; ".join(failed))
