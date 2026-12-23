"""The JSON addresses of the apps: tokens, and everything in the table of api/routes.py.

A web page can never use them through the owner's browser: the session cookie is not read here, only a token in
the header together with a proof signed by the device. A request that brings a browser session must also pass the
check of server/forms.py.
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from typing import Any

from asgiref.sync import iscoroutinefunction
from django.db import IntegrityError
from django.http import HttpRequest, HttpResponse
from pydantic import BaseModel, ValidationError

from connector.data import in_db
from connector.parts import parts
from connector.settings import Settings
from paperwork.records import Refused

from . import shapes
from .access import DeviceCaller, NotAllowed
from .routes import ADDRESSES, Address, Call

log = logging.getLogger("connector.api")
APP_VERSION = re.compile(r"(\w{1,20})/(\d{1,9})")
WORDS = {
    "sign_in_again": "Please sign in again.",
    "bad_proof": "This request was not signed by the device.",
    "clock_is_off": "The clock of this device is off.",
    "update_needed": "Please update the app.",
    "too_many_requests": "Too many requests in a short time. Please wait a minute.",
}


def reply(status: int, body: dict[str, Any]) -> HttpResponse:
    return HttpResponse(json.dumps(body, default=str), status=status, content_type="application/json")


def problem(status: int, code: str, words: str = "", **more: Any) -> HttpResponse:
    answer = reply(status, {"error": code, "message": words or WORDS.get(code, "This did not work."), **more})
    if status == 401:
        answer["WWW-Authenticate"] = f'DPoP error="invalid_token", error_description="{code}"'
    return answer


@dataclass(frozen=True)
class Asked:
    method: str
    path: str
    authorization: str
    proof: str
    version: str


def check_version(version: str, settings: Settings) -> None:
    """Below the lowest supported version nothing is started, so nothing is half done."""
    found = APP_VERSION.fullmatch(version)
    client = settings.app_clients.get(found[1]) if found else None
    if found is None or client is None or int(found[2]) < client.oldest_version:
        raise NotAllowed("update_needed", 426)


async def who_asks(asked: Asked) -> DeviceCaller:
    """The device behind a request, or NotAllowed. Used for the JSON addresses and for files."""
    settings = parts().settings
    check_version(asked.version, settings)
    kind, _, token = asked.authorization.partition(" ")
    if kind.lower() != "dpop" or not token or len(token) > 200:
        raise NotAllowed("sign_in_again")
    print_ = parts().apps.proofs.check(asked.proof, asked.method, settings.public_url + asked.path, token)
    who = await in_db(parts().apps.caller, token, print_)
    if not parts().limits.allow("device", str(who.device.pk), settings.app_rate):
        raise NotAllowed("too_many_requests", 429)
    return who


def refusal(reason: NotAllowed) -> HttpResponse:
    more: dict[str, Any] = {"server_time": int(time.time())} if reason.code == "clock_is_off" else {}
    return problem(reason.status, reason.code, **more)


def current_of(value: Any, call: Call) -> Any:
    """The server's copy, for the screen that shows both versions."""
    from connector.data import business
    from paperwork.records import profile_of
    from paperwork.reminders import today_in

    settings = call.parts.settings
    with business(call.tenant):
        fresh = type(value)._default_manager.filter(pk=value.pk).first()
        if fresh is None:
            return None
        day = today_in(call.who.owner.zone)
        change = shapes.change(fresh, settings, day, profile_of(call.tenant, settings))
    return json.loads(change.model_dump_json(exclude_none=True))


def find(method: str, path: str) -> tuple[Address, dict[str, str]] | int:
    """The address, or the right error status."""
    status = 404
    for address in ADDRESSES:
        found = address.pattern.fullmatch(path)
        if found:
            if address.method == method:
                return address, found.groupdict()
            status = 405
    return status


async def api(request: HttpRequest, path: str) -> HttpResponse:
    from uuid import UUID

    try:
        who = await who_asks(
            Asked(
                request.method or "",
                request.path,
                request.headers.get("Authorization", ""),
                request.headers.get("DPoP", ""),
                request.headers.get("X-App-Version", ""),
            )
        )
    except NotAllowed as reason:
        return refusal(reason)
    found = find(request.method or "", "/" + path)
    if isinstance(found, int):
        return problem(found, "not_found" if found == 404 else "wrong_method", "This address does not exist.")
    address, texts = found
    values: list[BaseModel] = []
    if address.takes is not None:
        if request.content_type != "application/json":
            return problem(415, "wrong_type", "Send JSON.")
        try:
            values.append(address.takes.model_validate_json(request.body))
        except ValidationError as reason:
            errors = [
                {"field": ".".join(map(str, error["loc"])), "problem": error["type"]}
                for error in reason.errors(include_url=False, include_input=False, include_context=False)[:20]
            ]
            return problem(422, "check_fields", "Some fields are not right.", fields=errors)
    call = Call(who, parts(), {key: request.GET.get(key, "") for key, _ in address.query})
    ids = {name: UUID(text) for name, text in texts.items()}
    try:
        if iscoroutinefunction(address.handler):
            answer: Any = await address.handler(call, *values, **ids)
        else:
            answer = await in_db(address.handler, call, *values, **ids)
    except Refused as reason:
        more = dict(reason.more)
        if "current" in more:
            more["current"] = await in_db(current_of, more["current"], call)
        return problem(reason.status, reason.code, reason.words, **more)
    except NotAllowed as reason:
        return refusal(reason)
    except IntegrityError:
        # The unique key of an id: it belongs to another business, or two different records used one id.
        log.warning("an id or a rule of the database refused a write: %s %s", address.method, address.path)
        return problem(409, "id_taken", "This id cannot be used.")
    except Exception:
        log.exception("unexpected problem: %s %s", address.method, address.path)
        return problem(500, "our_side", "Something went wrong on our side. Please try again.")
    return HttpResponse(answer.model_dump_json(), content_type="application/json")


async def token(request: HttpRequest) -> HttpResponse:
    """OAuth 2.0 token address of our own apps. Errors use the words of the standard."""

    def no(status: int, code: str, **more: Any) -> HttpResponse:
        return reply(status, {"error": code, **more})

    if request.method != "POST":
        return no(405, "invalid_request")
    settings, apps = parts().settings, parts().apps
    form = {key: request.POST.get(key, "")[:300] for key in ("grant_type", "client_id", "code", "code_verifier")}
    form |= {key: request.POST.get(key, "")[:300] for key in ("redirect_uri", "refresh_token")}
    if form["client_id"] not in settings.app_clients:
        return no(400, "invalid_client")
    try:
        check_version(request.headers.get("X-App-Version", ""), settings)
        print_ = apps.proofs.check(
            request.headers.get("DPoP", ""), "POST", settings.public_url + "/app/token", None
        )
    except NotAllowed as reason:
        if reason.code == "update_needed":
            return no(426, "update_needed")
        more = {"server_time": int(time.time())} if reason.code == "clock_is_off" else {}
        return no(400, "invalid_dpop_proof", reason=reason.code, **more)
    if form["grant_type"] == "authorization_code":
        given = await in_db(
            apps.swap_code, form["client_id"], form["code"], form["code_verifier"], form["redirect_uri"], print_
        )
    elif form["grant_type"] == "refresh_token":
        given = await in_db(apps.renew, form["client_id"], form["refresh_token"], print_)
    else:
        return no(400, "unsupported_grant_type")
    return reply(200, given) if given else no(400, "invalid_grant")
