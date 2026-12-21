"""Lets the type checker read Django's settings without real values."""

import os

os.environ.setdefault("BC_DATABASE_URL", "postgresql://nobody@localhost/none")

from server.settings import *  # noqa: F403
