"""Puts the app's own parts together once, for the pages, the Claude tools and the commands."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

import httpx

from api.access import AppAccess
from intake.captures import Intake
from intake.companies import ClaudeWriter, OpenRouterSpeech, Speech, Writer
from intake.files import Store
from intake.gateway import Gateway
from intake.jobs import Runner
from intake.models import Job
from paperwork.leaving import RemovalLog

from .accounts import Accounts
from .actions import Actions
from .claude_access import ClaudeAccess
from .connections import Connections
from .crypto import Box
from .data import in_db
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
    apps: AppAccess
    store: Store
    gateway: Gateway
    intake: Intake
    jobs: Runner
    removals: RemovalLog
    ai_http: httpx.AsyncClient
    exports: asyncio.Semaphore  # one at a time: each is a large file


_current: Parts | None = None


def make(
    settings: Settings,
    transport: httpx.AsyncBaseTransport | None = None,
    speech: Speech | None = None,
    writer: Writer | None = None,
) -> Parts:
    global _current
    box, http = Box(settings.encryption_keys.get_secret_value()), ProviderHttp(settings, transport)
    connections = Connections(box, http, settings)
    store, gateway, removals = Store(box, settings), Gateway(settings), RemovalLog(settings.files_dir)
    ai_http = httpx.AsyncClient(follow_redirects=False)
    speech, writer = speech or OpenRouterSpeech(settings, ai_http), writer or ClaudeWriter(settings)
    intake, jobs = Intake(store, gateway, speech, writer, settings), Runner(settings)

    async def log_removal(job: Job) -> None:
        await in_db(removals.add, job.tenant_id, job.word, job.target)

    jobs.work = {
        "capture": intake.capture,
        "message": intake.message,
        "pdf": intake.pdf,
        "forget": intake.forget,
        "log": log_removal,
    }
    jobs.gave_up = {"capture": intake.capture_gave_up, "message": intake.message_gave_up}
    _current = Parts(
        settings=settings,
        http=http,
        accounts=Accounts(box, settings),
        claude=ClaudeAccess(box, settings),
        connections=connections,
        actions=Actions(connections, settings),
        limits=Limits(),
        apps=AppAccess(box, settings),
        store=store,
        gateway=gateway,
        intake=intake,
        jobs=jobs,
        removals=removals,
        ai_http=ai_http,
        exports=asyncio.Semaphore(1),
    )
    return _current


def parts() -> Parts:
    if _current is None:
        raise RuntimeError("make() has not run yet")
    return _current
