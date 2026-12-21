from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandParser

from connector.accounts import Accounts
from connector.crypto import Box
from server.settings import VALUES


class Command(BaseCommand):
    help = "Make a business and its owner, or a new sign-in link for an owner who lost access."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--business", required=True)
        parser.add_argument("--email", required=True)
        parser.add_argument("--timezone", required=True, help="such as Asia/Dhaka")

    def handle(self, *args: Any, **options: Any) -> None:
        accounts = Accounts(Box(VALUES.encryption_keys.get_secret_value()), VALUES)
        token = accounts.invite(options["business"], options["email"], options["timezone"])
        self.stdout.write("Open this link once to set the password and the authenticator code:")
        self.stdout.write(f"{VALUES.public_url}/welcome/{token}")
