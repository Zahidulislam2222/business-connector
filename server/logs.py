"""One log format for the whole process. Links that let someone in never reach the log, whoever writes the line."""

from __future__ import annotations

import logging
import re

SECRET_LINK = re.compile(r"(/welcome/)[^\s'\"<>?]+")


class SafeFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return SECRET_LINK.sub(r"\1-", super().format(record))


def set_up(level: str) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(SafeFormatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    logging.basicConfig(level=level, handlers=[handler], force=True)
    # These print full addresses, which can hold customer emails and one-time codes.
    for name in ("httpx", "httpcore", "mcp"):
        logging.getLogger(name).setLevel(logging.WARNING)
