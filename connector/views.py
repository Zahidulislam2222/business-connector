"""The owner's pages: sign in, approve or refuse, connections, and the list of everything that happened."""

from __future__ import annotations

import base64
import functools
import io
import re
import time
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

import pyotp
import segno
from asgiref.sync import sync_to_async
from django.contrib.auth import alogin, alogout
from django.db import connection
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.http.response import HttpResponseBase
from django.shortcuts import render
from django.urls import reverse
from django.utils.http import urlencode
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from paperwork.leaving import open_request

from .accounts import Owner, owner_of
from .actions import NotPossible, lines, summary
from .claude_access import REQUEST
from .data import business, in_db
from .forms import KeyForm, SignInForm, WelcomeForm
from .models import Action, Activity
from .parts import parts
from .providers.http import NAMES, ProviderProblem

UUID_TEXT = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
SAFE_NEXT = re.compile(
    rf"/(?:home|connections|activity|business|account(?:/remove)?|(?:actions|documents|restored)/{UUID_TEXT}"
    r"|allow\?request=[A-Za-z0-9_-]{20,100})"
)
STARTED = "started"
OPEN_WHILE_LEAVING = ("sign_out", "export_all")  # everything else waits while a business is being removed
OwnerView = Callable[..., Awaitable[HttpResponseBase]]
Page = Callable[..., Any]  # Django accepts async pages, but its types only describe the others


# Shared parts


def shared_values(request: HttpRequest) -> dict[str, Any]:
    settings = parts().settings
    return {
        "product": settings.product_name,
        "maker": settings.maker_name,
        "code_url": settings.code_url,
        "refresh_days": settings.refresh_token_days,
        "mcp_url": settings.mcp_url,
        "approval_minutes": settings.approval_minutes,
        "terms_date": settings.terms_date,
        "apps_released": settings.apps_released,
        "speech_company": settings.speech_company,
        "draft_company": settings.draft_company,
        "draft_photos": settings.draft_photos,
        "keep": {
            "purge": settings.purge_removed_days,
            "voice": settings.voice_days_after_draft,
            "voice_max": settings.voice_days_max,
            "wait": settings.removal_wait_days,
        },
    }


def page(request: HttpRequest, template: str, status: int = 200, **values: Any) -> HttpResponse:
    return render(request, f"connector/{template}.html", values, status=status)


def problem(request: HttpRequest, status: int, text: str, owner: Owner | None = None) -> HttpResponse:
    return page(request, "message", status, title="That did not work", text=text, owner=owner)


def form_refused(request: HttpRequest, reason: str = "") -> HttpResponse:
    return problem(request, 403, "This form is no longer valid. Go back, reload the page and try again.")


def not_found(request: HttpRequest, exception: Exception | None = None) -> HttpResponse:
    return problem(request, 404, "This page does not exist.")


def server_error(request: HttpRequest) -> HttpResponse:
    return problem(request, 500, "Something went wrong on our side. Nothing was sent twice. Please try again.")


async def signed_in(request: HttpRequest) -> Owner | None:
    try:
        return await session_owner(request)
    finally:
        # Reading the session took a database connection. Give it back before the page does its own work, or
        # a few slow pages would use up all connections.
        await sync_to_async(lambda: connection.close())()  # looked up inside the thread that holds it


async def session_owner(request: HttpRequest) -> Owner | None:
    user = await request.auser()
    if not user.is_authenticated:
        return None
    oldest = time.time() - parts().settings.session_hours * 3600
    if await request.session.aget(STARTED, 0) < oldest:
        await alogout(request)
        return None
    return owner_of(user)


def is_leaving(tenant: UUID) -> bool:
    with business(tenant):
        return open_request(tenant) is not None


def owned(view: OwnerView) -> Page:
    """Only for a signed-in owner. After signing in, the owner returns to the page that was asked for."""

    @csrf_protect
    @functools.wraps(view)
    async def check(request: HttpRequest, **values: Any) -> HttpResponseBase:
        owner = await signed_in(request)
        if owner is None:
            target = request.get_full_path()
            known = request.method == "GET" and SAFE_NEXT.fullmatch(target)
            return HttpResponseRedirect(reverse("signin") + ("?" + urlencode({"next": target}) if known else ""))
        if await in_db(is_leaving, owner.tenant_id) and view.__name__ not in OPEN_WHILE_LEAVING:
            return HttpResponseRedirect(reverse("remove_all"))
        return await view(request, owner, **values)

    return check


def leave(request: HttpRequest, owner: Owner, url: str, name: str) -> HttpResponse:
    """A small page in between: browsers block a form that redirects straight to another site."""
    return page(request, "leave", owner=owner, url=url, name=name)


# Public pages


def simple(name: str) -> Page:
    @require_GET
    async def show(request: HttpRequest) -> HttpResponse:
        return page(request, name, owner=await signed_in(request))

    return show


@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
@csrf_protect
async def sign_in(request: HttpRequest) -> HttpResponse:
    wanted = request.GET.get("next", "")
    if request.method == "GET":
        return page(request, "signin")
    settings = parts().settings
    if not parts().limits.allow("login", request.META.get("REMOTE_ADDR", ""), settings.login_rate):
        return page(request, "signin", 429, error="Too many tries. Please wait a minute.")
    form = SignInForm(request.POST)
    user = await in_db(parts().accounts.sign_in, **form.cleaned_data) if form.is_valid() else None
    if user is None:
        error = (
            "The details are not right, or this code was already used. Wait for the next code and try again. "
            f"After {settings.failed_logins_before_lock} wrong tries, sign-in pauses for "
            f"{settings.lock_minutes} minutes."
        )
        return page(request, "signin", 401, error=error)
    await alogin(request, user)
    await request.session.aset(STARTED, int(time.time()))
    return HttpResponseRedirect(wanted if SAFE_NEXT.fullmatch(wanted) else reverse("home"))


@require_POST
@owned
async def sign_out(request: HttpRequest, owner: Owner) -> HttpResponse:
    await alogout(request)
    return HttpResponseRedirect(reverse("front"))


@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
@csrf_protect
async def welcome(request: HttpRequest, token: str) -> HttpResponse:
    accounts, error = parts().accounts, ""
    if request.method == "POST":
        form = WelcomeForm(request.POST)
        if form.is_valid():
            error = await in_db(
                accounts.accept_invite, token, form.cleaned_data["password"], form.cleaned_data["code"]
            )
        else:
            error = " ".join(str(text) for texts in form.errors.values() for text in texts)
        if not error:
            return page(
                request, "signin", notice="Your sign-in is ready. Use a new code to sign in.", action="/signin"
            )
    invite = await in_db(accounts.open_invite, token)
    if invite is None:
        return problem(request, 404, "This link has expired or was already used. Ask for a new one.")
    link = pyotp.TOTP(invite.secret).provisioning_uri(invite.user.email, issuer_name=parts().settings.product_name)
    picture = io.BytesIO()
    segno.make(link).save(picture, kind="svg", scale=5, border=2, light="#fff")
    return page(
        request,
        "welcome",
        400 if error else 200,
        error=error,
        email=invite.user.email,
        business=invite.user.tenant.name,
        secret=invite.secret,
        minimum=parts().settings.min_password,
        picture="data:image/svg+xml;base64," + base64.b64encode(picture.getvalue()).decode(),
    )


# Requests


def shown(row: Action, owner: Owner) -> dict[str, Any]:
    return {
        "id": row.pk,
        "state": row.state,
        "state_text": row.get_state_display(),
        "title": row.get_kind_display(),
        "summary": summary(row.kind, row.payload, owner.zone),
        "lines": lines(row.kind, row.payload, owner.zone),
        "message": row.message,
        "exact": row.payload_hash,
        "may_close": parts().actions.may_close(row),
        "created": row.created_at.astimezone(owner.zone).strftime("%d %b %Y, %H:%M"),
        "expires": row.expires_at.astimezone(owner.zone).strftime("%H:%M"),
    }


@require_GET
@owned
async def home(request: HttpRequest, owner: Owner) -> HttpResponse:
    found = await in_db(parts().actions.latest, owner.tenant_id, parts().settings.list_results)
    rows = [shown(row, owner) for row in found]
    overview = await in_db(parts().connections.overview, owner.tenant_id)
    return page(
        request,
        "home",
        owner=owner,
        waiting=[r for r in rows if r["state"] == "waiting"],
        decided=[r for r in rows if r["state"] != "waiting"],
        missing=", ".join(NAMES[p] for p, v in overview.items() if v["status"] != "connected"),
        claude=await in_db(parts().claude.allowed, owner),
    )


@require_GET
@owned
async def action(request: HttpRequest, owner: Owner, action_id: UUID) -> HttpResponse:
    row = await in_db(parts().actions.get, owner.tenant_id, action_id)
    if row is None:
        return problem(request, 404, "There is no such request.", owner)
    return page(request, "action", owner=owner, action=shown(row, owner))


@require_POST
@owned
async def approve(request: HttpRequest, owner: Owner, action_id: UUID) -> HttpResponse:
    try:
        await parts().actions.approve(owner, action_id, request.POST.get("exact", ""))
    except NotPossible as reason:
        return problem(request, 409, str(reason), owner)
    return HttpResponseRedirect(reverse("action", args=[action_id]))


@require_POST
@owned
async def refuse(request: HttpRequest, owner: Owner, action_id: UUID) -> HttpResponse:
    try:
        await in_db(parts().actions.refuse, owner, action_id, request.POST.get("exact", ""))
    except NotPossible as reason:
        return problem(request, 409, str(reason), owner)
    return HttpResponseRedirect(reverse("action", args=[action_id]))


@require_POST
@owned
async def close(request: HttpRequest, owner: Owner, action_id: UUID) -> HttpResponse:
    """For a change that could not be checked: the owner looked and says what happened."""
    try:
        await in_db(parts().actions.close_by_owner, owner, action_id, request.POST.get("happened") == "yes")
    except NotPossible as reason:
        return problem(request, 409, str(reason), owner)
    return HttpResponseRedirect(reverse("action", args=[action_id]))


def activity_rows(tenant: UUID, before: int | None, count: int) -> list[Activity]:
    with business(tenant):
        rows = Activity.objects.order_by("-id")
        return list((rows.filter(id__lt=before) if before else rows)[:count])


@require_GET
@owned
async def activity(request: HttpRequest, owner: Owner) -> HttpResponse:
    before, size = request.GET.get("before", ""), parts().settings.list_results
    newest = int(before) if re.fullmatch(r"[0-9]{1,17}", before) else None
    found = await in_db(activity_rows, owner.tenant_id, newest, size + 1)
    rows = [
        {
            "at": row.at.astimezone(owner.zone).strftime("%d %b %Y, %H:%M:%S"),
            "who": row.get_actor_display(),
            "what": row.action,
            "outcome": row.outcome,
            "words": row.detail.get("words"),
            "action_id": row.detail.get("action"),
        }
        for row in found[:size]
    ]
    older = found[size - 1].pk if len(found) > size else None
    return page(request, "activity", owner=owner, rows=rows, older=older)


# Connections


async def connection_page(request: HttpRequest, owner: Owner, status: int = 200, error: str = "") -> HttpResponse:
    overview = await in_db(parts().connections.overview, owner.tenant_id)
    grants = await in_db(parts().claude.allowed, owner)
    words = {
        "connected": "Connected",
        "needs_reconnect": "Needs connecting again",
        "not_connected": "Not connected",
    }
    return page(
        request,
        "connections",
        status,
        owner=owner,
        error=error,
        tools=[
            {
                "key": key,
                "name": NAMES[key],
                "ready": parts().connections.available(key),
                "key_starts": " or ".join(parts().connections.key_prefixes(key)),
                "status_text": words[values["status"]],
                **values,
            }
            for key, values in overview.items()
        ],
        claude=[
            {
                "id": grant.pk,
                "name": grant.client_name,
                "may_request": REQUEST in grant.scopes,
                "since": grant.created_at.astimezone(owner.zone).strftime("%d %b %Y, %H:%M"),
            }
            for grant in grants
        ],
    )


@require_GET
@owned
async def connections(request: HttpRequest, owner: Owner) -> HttpResponse:
    return await connection_page(request, owner)


@require_POST
@owned
async def connect(request: HttpRequest, owner: Owner, provider: str) -> HttpResponse:
    if not parts().connections.available(provider):
        raise Http404
    url = await parts().connections.begin(owner, request.session.session_key or "", provider)
    return leave(request, owner, url, NAMES[provider])


@require_GET
@owned
async def connected(request: HttpRequest, owner: Owner, provider: str) -> HttpResponse:
    state, code = request.GET.get("state"), request.GET.get("code")
    if not state or not code:
        return await connection_page(request, owner, 400, f"{NAMES[provider]} was not connected.")
    try:
        await parts().connections.finish(owner, request.session.session_key or "", provider, state, code)
    except ProviderProblem as reason:
        return await connection_page(request, owner, 400, str(reason))
    return HttpResponseRedirect(reverse("connections"))


@sensitive_post_parameters()
@require_POST
@owned
async def use_key(request: HttpRequest, owner: Owner, provider: str) -> HttpResponse:
    if not parts().connections.key_prefixes(provider):
        raise Http404
    form = KeyForm(request.POST)
    try:
        await parts().connections.connect_with_key(
            owner, provider, form.cleaned_data["key"] if form.is_valid() else ""
        )
    except ProviderProblem as reason:
        return await connection_page(request, owner, 400, str(reason))
    return HttpResponseRedirect(reverse("connections"))


@require_POST
@owned
async def disconnect(request: HttpRequest, owner: Owner, provider: str) -> HttpResponse:
    await parts().connections.disconnect(owner, provider)
    return HttpResponseRedirect(reverse("connections"))


# Claude's access


@require_http_methods(["GET", "POST"])
@owned
async def allow(request: HttpRequest, owner: Owner) -> HttpResponse:
    gone = "This connection request has expired. Go back to Claude and connect again."
    if request.method == "GET":
        token = request.GET.get("request", "")
        waiting = await in_db(parts().claude.waiting, token)
        if waiting is None:
            return problem(request, 404, gone, owner)
        return page(request, "allow", owner=owner, waiting=waiting, request_token=token)
    url = await in_db(
        parts().claude.decide,
        owner,
        request.POST.get("request", ""),
        allow=request.POST.get("choice") == "allow",
        may_request=request.POST.get("may_request") == "yes",
    )
    return problem(request, 404, gone, owner) if url is None else leave(request, owner, url, "Claude")


@require_POST
@owned
async def remove_claude(request: HttpRequest, owner: Owner, grant_id: UUID) -> HttpResponse:
    await in_db(parts().claude.stop, owner, grant_id)
    return HttpResponseRedirect(reverse("connections"))
