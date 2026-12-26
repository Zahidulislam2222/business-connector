"""Our own server with made-up data, for the screen tests of the iPhone app on the same computer.

uv run python ios/Tests/server.py <file for the account>

It needs an empty PostgreSQL: BC_TEST_ADMIN_URL, as for the server's own tests. HubSpot, Google, Stripe and the AI
companies are stand-ins, so nothing leaves this computer and nothing costs money. Every start begins empty.
"""

import asyncio
import base64
import json
import os
import re
import secrets
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
os.chdir(ROOT)
NAME, PORT, EMAIL, BUSINESS = "bc_ios_screens", "8400", "iphone@example.test", "Hill Plumbing"
ADMIN = os.environ["BC_TEST_ADMIN_URL"]
PLACE = urlsplit(ADMIN)
WORD = PLACE.password or ""  # as the server's own tests do, so that both can use one throwaway database


def empty_database() -> str:
    with psycopg.connect(ADMIN, autocommit=True) as conn:
        conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(NAME)))
        for role in ("connector_owner", "connector_app"):
            there = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone()
            how = sql.SQL("ALTER" if there else "CREATE")
            conn.execute(
                sql.SQL("{} ROLE {} LOGIN PASSWORD {}").format(how, sql.Identifier(role), sql.Literal(WORD))
            )
        conn.execute(sql.SQL("CREATE DATABASE {} OWNER connector_owner").format(sql.Identifier(NAME)))
    return f"postgresql://connector_app:{WORD}@{PLACE.hostname}:{PLACE.port or 5432}/{NAME}"


os.environ |= {
    "DJANGO_SETTINGS_MODULE": "server.settings",
    "BC_DATABASE_URL": empty_database(),
    "BC_SECRET_KEY": secrets.token_hex(32),
    "BC_ENCRYPTION_KEYS": "k1:" + base64.b64encode(secrets.token_bytes(32)).decode(),
    "BC_PUBLIC_URL": f"http://localhost:{PORT}",
    "BC_FILES_DIR": tempfile.mkdtemp(prefix="bc-files-"),
    "BC_GOOGLE_CLIENT_ID": "stand-in",
    "BC_GOOGLE_CLIENT_SECRET": "stand-in",
    "BC_ANTHROPIC_KEY": "stand-in",
    "BC_OPENROUTER_KEY": "stand-in",
    "BC_IOS_DEBUG_RETURN": "true",
    "BC_LOGIN_RATE": "1000",
    "BC_PAGE_RATE": "5000",
    "BC_FILES_FREE_BYTES_MIN": "1000",
}

import django  # noqa: E402

django.setup()
import pyotp  # noqa: E402
import uvicorn  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.db import connections  # noqa: E402
from fakes import World  # noqa: E402

from connector.parts import make  # noqa: E402
from intake.gateway import Answer  # noqa: E402
from server.asgi import build  # noqa: E402
from server.logs import set_up  # noqa: E402
from server.settings import VALUES  # noqa: E402


class Speech:
    """Hears the same sentence in every recording."""

    def worst(self, seconds: int) -> float:
        return 0.001

    async def hear(self, sound: bytes, seconds: int, words: list[str]) -> Answer[str]:
        await asyncio.sleep(1)
        return Answer("Job for Anna Cole. Two kitchen taps and one old pipe to take away.", 500)


class Writer:
    """Finds names of the price list in the note. No intelligence, but the same form."""

    def worst(self, form: object, text: str, photos: list[bytes]) -> float:
        return 0.001

    async def fill(self, form: object, text: str, photos: list[bytes]) -> Answer[dict[str, object]]:
        await asyncio.sleep(1)
        if "message" in form.version:  # type: ignore[attr-defined]
            await asyncio.sleep(14)  # long enough to leave the page while it is being written
            return Answer({"message": "Hello, this is about your document. Could you have a look?"}, 500)
        note = text.split("<note>")[1].split("</note>")[0].lower()
        lines: list[dict[str, object]] = [
            {"item": key, "name": name.strip(), "quantity": "2", "said": "two kitchen taps", "unsure": False}
            for key, name in re.findall(r"^(p\d+) \| ([^|]+) \|", text, re.M)
            if name.strip().lower() in note
        ]
        pipe = {"item": "", "name": "Take away old pipe", "quantity": "1", "said": "one old pipe", "unsure": True}
        lines += [pipe] if "old pipe" in note else []
        customer = "Anna Cole" if "anna" in note else ""
        doubts = ["The old pipe has no price in your list."] if "old pipe" in note else []
        return Answer({"about": "Kitchen taps", "customer": customer, "lines": lines, "doubts": doubts}, 500)


def main(account: Path) -> None:
    connections.settings["owner"] = connections.settings["default"] | {"USER": "connector_owner"}
    call_command("migrate", database="owner", verbosity=0)
    connections["owner"].close()
    parts = make(VALUES, World(), Speech(), Writer())
    token = parts.accounts.invite(BUSINESS, EMAIL, "Europe/London")
    secret, password = parts.accounts.open_invite(token).secret, secrets.token_urlsafe(12)
    problem = parts.accounts.accept_invite(token, password, pyotp.TOTP(secret).at(time.time() - 30))
    if problem:
        raise SystemExit(problem)
    account.write_text(json.dumps({"email": EMAIL, "password": password, "secret": secret}), encoding="utf-8")
    connections.close_all()
    set_up("INFO")
    uvicorn.run(build(parts), host="127.0.0.1", port=int(PORT), access_log=False, log_config=None)


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
