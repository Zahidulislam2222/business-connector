"""Web pages for our own apps and for what only the web can do: signing a device in, approving on a device without
its own approval key, a lost phone, taking everything out, and removing the business."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from django.http import HttpRequest, HttpResponse, HttpResponseRedirect, JsonResponse, StreamingHttpResponse
from django.http.response import HttpResponseBase
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from connector.accounts import Owner
from connector.data import business, in_db
from connector.forms import SignInForm
from connector.parts import parts
from connector.views import owned, problem, signed_in
from paperwork import documents, leaving, records, restoring
from paperwork.letters import not_printable
from paperwork.models import Document, Profile, RestoreCheck
from paperwork.records import Refused
from paperwork.reminders import today_in
from paperwork.totals import CURRENCIES, written

from . import shapes, wire
from .access import NotAllowed
from .forms import ContactForm, DetailsForm, ProveForm
from .streams import make_export, send_and_close

TITLES = {"quote": "Quote", "invoice": "Invoice", "credit_note": "Credit note"}
GONE = "This sign-in has expired or was already used. Go back to the app and start again."
MISSING = {
    "no_lines": "Add at least one line.",
    "line_without_price": "A line still needs a price.",
    "no_customer": "Choose the customer.",
    "customer_without_address": "The customer needs an address.",
    "business_details_missing": "Add your legal name and address under Business details.",
    "tax_number_missing": "Add your tax number, or take the tax off the lines.",
    "numbers_not_confirmed": "Confirm your last numbers in the app first.",
    "restore_check_open": "Decide on this paper, or on its quote, under Needs you in the app first.",
    "letters_not_printable": "The PDF cannot print these letters. Take them out in the app:",
}


def show(request: HttpRequest, template: str, status: int = 200, **values: Any) -> HttpResponse:
    return render(request, f"api/{template}.html", values, status=status)


# Signing a device in. The password and code typed here open this one sign-in and no web session.


@require_GET
async def authorize(request: HttpRequest) -> HttpResponse:
    asked = {key: str(value)[:2_000] for key, value in request.GET.items()}
    try:
        token = await in_db(parts().apps.start, asked)
    except NotAllowed:
        return problem(request, 400, "This app is not known here, or its request is not complete.")
    return HttpResponseRedirect(f"{reverse('app_signin')}?request={token}")


@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
@csrf_protect
async def app_signin(request: HttpRequest) -> HttpResponse:
    values = request.GET if request.method == "GET" else request.POST
    token = values.get("request", "")
    waiting = await in_db(parts().apps.waiting, token)
    if waiting is None:
        return problem(request, 404, GONE)
    if request.method == "GET":
        return show(request, "signin", waiting=waiting, token=token)
    user, error = None, ""
    if not parts().limits.allow("login", request.META.get("REMOTE_ADDR", ""), parts().settings.login_rate):
        error = "Too many tries. Please wait a minute."
    else:
        form = SignInForm(request.POST)
        user = await in_db(parts().accounts.sign_in, **form.cleaned_data) if form.is_valid() else None
        if user is None:
            error = (
                "The details are not right, or this code was already used. Wait for the next code and try again."
            )
    if user is None:
        return show(request, "signin", 401, waiting=waiting, token=token, error=error)
    proof = await in_db(parts().apps.prove, token, user)
    if proof is None:
        return problem(request, 404, GONE)
    return show(
        request, "allow", waiting=waiting, token=token, proof=proof, business=user.tenant.name, email=user.email
    )


@require_POST
@csrf_protect
async def app_allow(request: HttpRequest) -> HttpResponse:
    token = request.POST.get("request", "")
    waiting = await in_db(parts().apps.waiting, token)
    url = await in_db(
        parts().apps.decide,
        token,
        request.POST.get("proof", ""),
        allow=request.POST.get("choice") == "allow",
    )
    if url is None or waiting is None:
        return problem(request, 404, GONE)
    scheme, _, rest = url.partition(":")
    return show(request, "leave", url=url, scheme=scheme, rest=rest, platform=waiting["platform"])


@require_GET
async def app_back(request: HttpRequest) -> HttpResponse:
    """The Android app opens this address itself. The page is seen only when the phone did not do that."""
    package = parts().settings.android_package
    query = request.META.get("QUERY_STRING", "")[:1_000]
    return show(request, "back", query=query, package=package)


@require_GET
async def asset_links(request: HttpRequest) -> HttpResponse:
    """Tells Android that this app may open our addresses."""
    settings = parts().settings
    target = {
        "namespace": "android_app",
        "package_name": settings.android_package,
        "sha256_cert_fingerprints": list(settings.android_fingerprints),
    }
    rows = [{"relation": ["delegate_permission/common.handle_all_urls"], "target": target}]
    return JsonResponse(rows if settings.android_fingerprints else [], safe=False)


@require_GET
async def apple_app(request: HttpRequest) -> HttpResponse:
    """Tells iPhones that the browser may hand the end of a sign-in to this app."""
    settings = parts().settings
    apps = [f"{settings.ios_team}.{settings.ios_bundle}"] if settings.ios_team else []
    return JsonResponse({"webcredentials": {"apps": apps}})


# Documents: looking, and issuing after a web sign-in


def load(owner: Owner, document_id: UUID) -> wire.DocumentOut | None:
    settings = parts().settings
    with business(owner.tenant_id):
        row = Document.objects.select_related("corrects").filter(pk=document_id, removed_at=None).first()
        return shapes.document(row, settings, today_in(owner.zone)) if row else None


def tone_of(kind: str, state: str) -> str:
    """The color of a state, as in both apps: contract/rules/tones.json."""
    if state in ("accepted", "invoiced", "paid") or (kind, state) == ("credit_note", "issued"):
        return "good"
    return "waiting" if state in ("draft", "issued") else "plain"


def document_values(row: wire.DocumentOut) -> dict[str, Any]:
    def money(value: int | None) -> str:
        return "" if value is None else written(value, row.currency)

    return {
        "row": row,
        "tone": tone_of(row.kind, row.state),
        "title": TITLES[row.kind],
        "lines": [
            {
                "name": line.name,
                "how_many": " ".join(filter(None, [line.quantity, line.unit])),
                "price": money(line.price),
                "tax": f"{line.tax_name} {line.tax_percent}%" if line.tax_percent is not None else "",
                "amount": money(line.amount),
            }
            for line in row.lines
        ],
        "taxes": [{"percent": tax.percent, "tax": money(tax.tax), "net": money(tax.net)} for tax in row.taxes],
        "net": money(row.net),
        "tax": money(row.tax),
        "total": money(row.total),
        "needs": [
            f"{MISSING.get(code, code)} {' '.join(row.cannot_print)}"
            if code == "letters_not_printable"
            else MISSING.get(code, code)
            for code in row.missing
        ],
    }


@require_GET
@owned
async def document(request: HttpRequest, owner: Owner, document_id: UUID) -> HttpResponse:
    row = await in_db(load, owner, document_id)
    if row is None:
        return problem(request, 404, "There is no such document.", owner)
    return show(request, "document", owner=owner, **document_values(row))


def load_lost(owner: Owner, check_id: UUID) -> tuple[RestoreCheck, dict[str, Any]] | None:
    """A document that only a device still has, with every word and sum it would get back."""
    with business(owner.tenant_id):
        row = RestoreCheck.objects.filter(pk=check_id, kind="document", closed_at=None).first()
        if row is None:
            return None
        _, lines, totals = restoring.rebuilt(owner.tenant_id, row.claimed)
        quote_id = row.claimed.get("from_quote_id")
        quote = Document.objects.filter(pk=quote_id).values_list("number", flat=True).first() if quote_id else None
    claimed = row.claimed

    def money(value: int | None) -> str:
        return "" if value is None else written(value, claimed["currency"])

    net, tax, total = claimed["sums"]
    return row, {
        "row": claimed
        | {
            "state": "lost",
            "corrects_number": claimed["corrects"],
            "from_quote": quote or ("a quote that is not here" if quote_id else ""),
            "issued_on": restoring.day(claimed, "issued_on"),
            "due_on": restoring.day(claimed, "due_on"),
            "supply_on": restoring.day(claimed, "supply_on"),
        },
        "tone": "waiting",
        "title": TITLES[claimed["kind"]],
        "lines": [
            {
                "name": line.name,
                "how_many": " ".join(filter(None, [shapes.text_of(line.quantity), line.unit])),
                "price": money(line.price),
                "tax": f"{line.tax_name} {shapes.text_of(line.tax_percent)}%"
                if line.tax_percent is not None
                else "",
                "amount": money(amount),
            }
            for line, amount in zip(lines, totals.line_net, strict=True)
        ],
        "taxes": [
            {"percent": shapes.text_of(group.percent), "tax": money(group.tax), "net": money(group.net)}
            for group in totals.groups
        ],
        "net": money(net),
        "tax": money(tax),
        "total": money(total),
        "check": row.pk,
        "exact": records.exact(claimed),
        "cannot_print": not_printable(claimed),
    }


def take_back_here(owner: Owner, check_id: UUID, exact: str, apply: bool) -> None:
    with business(owner.tenant_id):
        restoring.decide(owner.tenant_id, owner.user_id, check_id, apply=apply, approved=exact)


@require_http_methods(["GET", "POST"])
@owned
async def restored(request: HttpRequest, owner: Owner, check_id: UUID) -> HttpResponse:
    """For a device that cannot approve: look at a document that a restore lost, and take it back or not."""
    found = await in_db(load_lost, owner, check_id)
    if found is None:
        return problem(request, 404, "This was decided already, or it does not exist.", owner)
    if request.method == "GET":
        return show(request, "document", owner=owner, **found[1])
    apply = request.POST.get("choice") == "take"
    try:
        await in_db(take_back_here, owner, check_id, request.POST.get("exact", ""), apply)
    except Refused as reason:
        return problem(request, reason.status, reason.words, owner)
    return HttpResponseRedirect(
        reverse("document", args=[found[0].claimed["id"]]) if apply else reverse("activity")
    )


def issue_here(owner: Owner, document_id: UUID, exact: str, confirmed: bool) -> None:
    with business(owner.tenant_id):
        documents.issue(
            owner.tenant_id,
            owner.user_id,
            document_id,
            exact,
            owner.zone,
            parts().settings,
            details_confirmed=confirmed,
        )


@require_POST
@owned
async def issue(request: HttpRequest, owner: Owner, document_id: UUID) -> HttpResponse:
    confirmed = request.POST.get("details") == "yes"
    try:
        await in_db(issue_here, owner, document_id, request.POST.get("exact", ""), confirmed)
    except Refused as reason:
        return problem(request, reason.status, reason.words, owner)
    return HttpResponseRedirect(reverse("document", args=[document_id]))


# Business details


def details_of(owner: Owner) -> Profile:
    with business(owner.tenant_id):
        return records.profile_of(owner.tenant_id, parts().settings)


def save_details(owner: Owner, values: dict[str, Any], version: int, exact: str | None) -> None:
    with business(owner.tenant_id):
        row = records.profile_of(owner.tenant_id, parts().settings)
        now = shapes.profile(row).model_dump(include=set(wire.ProfileIn.model_fields))
        whole = wire.ProfileIn.model_validate(now | values).model_dump()
        records.save_profile(owner.tenant_id, version, whole, parts().settings, approved=exact)


@require_http_methods(["GET", "POST"])
@owned
async def details(request: HttpRequest, owner: Owner) -> HttpResponse:
    """Payment words, tax number and legal name take a second look before they change."""
    currencies = list(CURRENCIES)
    if request.method == "GET":
        row = await in_db(details_of, owner)
        saved = request.GET.get("saved") == "yes"
        return show(
            request,
            "details",
            owner=owner,
            row=row,
            currencies=currencies,
            notice="Saved." if saved else "",
        )
    form = DetailsForm(request.POST)
    if not form.is_valid():
        names = ", ".join(str(form.fields[name].label or name) for name in form.errors if name in form.fields)
        return show(
            request,
            "details",
            400,
            owner=owner,
            row=request.POST,
            currencies=currencies,
            error=f"Please check: {names or 'the form'}.",
        )
    values = dict(form.cleaned_data)
    version, exact = values.pop("version"), values.pop("exact") or None
    try:
        await in_db(save_details, owner, values, version, exact)
    except Refused as reason:
        if reason.code == "approval_needed":
            words = {"payment_words": "How to pay", "tax_number": "Tax number", "legal_name": "Legal name"}
            changed = [(words[name], values[name]) for name in reason.more["fields"]]
            return show(
                request,
                "details_confirm",
                owner=owner,
                changed=changed,
                values=values | {"version": version},
                exact=reason.more["fingerprint"],
            )
        return problem(request, reason.status, reason.words, owner)
    except ValueError:
        return problem(request, 400, "Something in the form is not right.", owner)
    return HttpResponseRedirect(reverse("details") + "?saved=yes")


# The account: devices, a lost phone, taking everything out


async def proved(request: HttpRequest, owner: Owner) -> bool:
    """Password and a fresh code, typed again. Needed for everything that could lock the owner out."""
    if not parts().limits.allow("login", request.META.get("REMOTE_ADDR", ""), parts().settings.login_rate):
        return False
    form = ProveForm(request.POST)
    if not form.is_valid():
        return False
    typed = form.cleaned_data
    user = await in_db(parts().accounts.sign_in, owner.email, typed["password"], typed["code"], "Confirmed again")
    return user is not None and user.pk == owner.user_id


NOT_PROVED = "The password or code is not right, or this code was already used. Wait for the next code."


def shown_time(value: Any, owner: Owner) -> str:
    return value.astimezone(owner.zone).strftime("%d %b %Y, %H:%M") if value else "not yet"


async def account_page(
    request: HttpRequest, owner: Owner, status: int = 200, codes: list[str] | None = None, **values: Any
) -> HttpResponse:
    apps = parts().apps
    systems = {
        client.platform: client.system or client.platform.capitalize()
        for client in parts().settings.app_clients.values()
    }
    rows = await in_db(apps.devices, owner)
    contact = await in_db(apps.second_contact, owner.user_id)
    return show(
        request,
        "account",
        status,
        owner=owner,
        devices=[
            {
                "id": row.pk,
                "name": row.name,
                "platform": systems.get(row.platform, row.platform),
                "since": shown_time(row.created_at, owner),
                "used": shown_time(row.last_used, owner),
            }
            for row in rows
        ],
        recovery=await in_db(apps.recovery_state, owner),
        contact=contact[0] if contact else "",
        codes=codes,
        **values,
    )


@require_GET
@owned
async def account(request: HttpRequest, owner: Owner) -> HttpResponse:
    return await account_page(request, owner)


@require_POST
@owned
async def remove_device(request: HttpRequest, owner: Owner, device_id: UUID) -> HttpResponse:
    """Also ends every web session, this one too: a lost phone may hold one."""
    await in_db(parts().apps.remove, owner, device_id)
    return HttpResponseRedirect(reverse("signin"))


@sensitive_post_parameters()
@require_POST
@owned
async def new_codes(request: HttpRequest, owner: Owner) -> HttpResponse:
    if not await proved(request, owner):
        return await account_page(request, owner, 401, error=NOT_PROVED)
    return await account_page(request, owner, codes=await in_db(parts().apps.new_recovery_codes, owner))


@sensitive_post_parameters()
@require_POST
@owned
async def set_contact(request: HttpRequest, owner: Owner) -> HttpResponse:
    form = ContactForm(request.POST)
    if not form.is_valid():
        return await account_page(request, owner, 400, error="Type an email address or a phone number.")
    if not await proved(request, owner):
        return await account_page(request, owner, 401, error=NOT_PROVED)
    await in_db(parts().apps.set_second_contact, owner, form.cleaned_data["contact"])
    return await account_page(request, owner, notice="Saved.")


@require_POST
@owned
async def export_all(request: HttpRequest, owner: Owner) -> HttpResponseBase:
    try:
        made, headers = await make_export(parts(), owner.tenant_id)
    except Refused as reason:
        return problem(request, reason.status, reason.words, owner)
    return StreamingHttpResponse(send_and_close(made), headers=headers, content_type="application/zip")


# Removing the business. The page is public, as Google Play asks; the form needs a sign-in.


@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
@csrf_protect
async def remove_all(request: HttpRequest) -> HttpResponse:
    owner, settings = await signed_in(request), parts().settings
    if owner is None:
        if request.method == "POST":
            return HttpResponseRedirect(reverse("signin") + "?next=/account/remove")
        return show(request, "remove", days=settings.removal_wait_days)
    error, choice = "", request.POST.get("choice", "")
    if request.method == "POST" and choice == "cancel":
        await in_db(leaving.cancel_removal, owner)
        return HttpResponseRedirect(reverse("home"))
    if request.method == "POST" and choice == "remove":
        if await proved(request, owner):
            row = await in_db(leaving.ask_removal, owner, settings)
            return show(request, "remove_asked", due=shown_time(row.due_at, owner))
        error = NOT_PROVED
    waiting = await in_db(open_removal, owner)
    return show(
        request,
        "remove",
        401 if error else 200,
        owner=owner,
        leaving=waiting is not None,
        due=shown_time(waiting.due_at, owner) if waiting else "",
        days=settings.removal_wait_days,
        error=error,
    )


def open_removal(owner: Owner) -> Any:
    with business(owner.tenant_id):
        return leaving.open_request(owner.tenant_id)
