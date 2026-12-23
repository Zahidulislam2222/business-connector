from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand

from api.contract import CONTRACT, as_text, openapi


class Command(BaseCommand):
    help = "Write contract/openapi.json again after a change in api/wire.py or api/routes.py. Needs no database."

    def handle(self, *args: Any, **options: Any) -> None:
        with open(CONTRACT / "openapi.json", "w", encoding="utf-8", newline="\n") as out:
            out.write(as_text(openapi()))
        self.stdout.write("contract/openapi.json is written")
