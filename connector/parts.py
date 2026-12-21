"""Puts the app's own parts together once, for the pages, the Claude tools and the commands."""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from .accounts import Accounts
from .actions import Actions
from .claude_access import ClaudeAccess
from .connections import Connections
from .crypto import Box
from .limits import Limits
from .providers.http import ProviderHttp
from .settings import Settings


@dataclass(frozen=True)
class Parts:
    settings: Settings
    http: ProviderHttp
    accounts: Accounts
    claude: ClaudeAccess
    connections: Connections
    actions: Actions
    limits: Limits


_current: Parts | None = None


def make(settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> Parts:
    global _current
    box, http = Box(settings.encryption_keys.get_secret_value()), ProviderHttp(settings, transport)
    connections = Connections(box, http, settings)
    _current = Parts(
        settings=settings,
        http=http,
        accounts=Accounts(box, settings),
        claude=ClaudeAccess(box, settings),
        connections=connections,
        actions=Actions(connections, settings),
        limits=Limits(),
    )
    return _current


def parts() -> Parts:
    if _current is None:
        raise RuntimeError("make() has not run yet")
    return _current
