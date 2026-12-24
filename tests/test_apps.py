"""Sign-in and tokens of our own apps: only the right device, only the right owner, only what was approved."""

from __future__ import annotations

import base64
import hashlib
import re
from html import unescape
from typing import Any
from uuid import uuid4

import httpx
import psycopg
import pytest
from apps import BACK, ORIGIN, App, b64, pack
from checks import WRONG, check
from conftest import Business, in_thread


async def test_an_app_signs_in_and_reads(shop: Business) -> None:
    phone = await App(shop).sign_in()
    me = await phone.do("GET", "/me")
    check(me["email"] == shop.email and me["device"]["this_one"] and me["device"]["can_approve"], me)
    check((await phone.do("GET", "/config"))["ai"]["why_not"] != "")
    # The browser that was used for it holds no web sign-in afterwards.
    check((await phone.browser.get("/home")).status_code == 302)
    page = await shop.web.get("/account")
    check("Allowed on" in page.text and me["device"]["name"].replace("'", "&#x27;") in page.text, page.text)


async def test_only_our_own_apps_and_their_own_addresses(shop: Business) -> None:
    app = App(shop)
    for wrong in (
        {"client_id": "other"},
        {"redirect_uri": "https://evil.example/back"},
        {"redirect_uri": "http://127.0.0.1:1/back"},
        {"redirect_uri": "com.mehzsolution.businessconnector:/back"},  # any app on a phone can take this one
        {"code_challenge_method": "plain"},
        {"code_challenge": "short"},
        {"dpop_jkt": ""},
        {"approval_key": b64(b"no key")},
        {"state": ""},
    ):
        check((await app.start(**wrong)).status_code == 400, wrong)
    pc = App(shop, "windows")
    for wrong in ("http://127.0.0.1:9/other", "http://127.0.0.1.evil.example:9/back", "http://localhost:9/back"):
        check((await pc.start(redirect_uri=wrong)).status_code == 400, wrong)
    check((await pc.start()).status_code == 200)


async def test_a_wrong_password_opens_nothing(shop: Business) -> None:
    app = App(shop)
    page = await app.start()
    check((await app.type_password(page, password=WRONG)).status_code == 401)
    check((await app.post(page, "/app/allow", choice="allow", proof="x" * 43)).status_code == 404)


async def test_the_permission_page_belongs_to_the_person_who_typed_the_password(shop: Business) -> None:
    """Somebody who knows only the address of a sign-in in progress cannot finish it."""
    app = App(shop)
    page = await app.start()
    allow = await app.type_password(page)
    check((await app.post(page, "/app/allow", choice="allow")).status_code == 404)
    check((await app.post(allow, "/app/allow", choice="allow")).status_code == 200)
    check((await app.post(allow, "/app/allow", choice="allow")).status_code == 404)  # once


async def test_refusing_gives_no_code(shop: Business) -> None:
    check(await App(shop).get_code("refuse") == "access_denied")


async def test_a_code_works_once_and_a_second_use_ends_the_device(shop: Business) -> None:
    app = App(shop)
    code = await app.get_code()
    app.take((await app.swap(code)).json())
    check((await app.swap(code)).json() == {"error": "invalid_grant"})
    check((await app.send("GET", "/me")).status_code == 401)
    check((await app.renew()).status_code == 400)


async def test_a_stolen_code_is_useless(shop: Business) -> None:
    app, thief = App(shop), App(shop)
    code = await app.get_code()
    thief.verifier = app.verifier
    check((await thief.swap(code)).status_code == 400)  # the thief even knows the secret, but not the key
    app = App(shop)
    check((await app.swap(await app.get_code(), code_verifier="v" * 64)).status_code == 400)


async def test_a_stolen_token_is_useless(shop: Business) -> None:
    app, thief = await App(shop).sign_in(), App(shop)
    thief.access, thief.refresh = app.access, app.refresh
    check((await thief.send("GET", "/me")).status_code == 401)
    check((await thief.renew()).status_code == 400)
    bearer = await app.http.get(
        "/api/v1/me", headers={"Authorization": f"Bearer {app.access}", "X-App-Version": "android/1"}
    )
    check(bearer.status_code == 401)
    check((await app.do("GET", "/me"))["email"] == shop.email)


async def test_every_part_of_a_proof_counts(shop: Business) -> None:
    app = await App(shop).sign_in()
    path = "/api/v1/me"

    async def status(proof: str) -> tuple[int, str]:
        answer = await app.send("GET", "/me", headers={"DPoP": proof})
        return answer.status_code, answer.json().get("error", "")

    good = app.proof("GET", path, app.access)
    check(await status(good) == (200, ""))
    check(await status(good) == (401, "bad_proof"))  # a copied proof
    for wrong in (
        app.proof("POST", path, app.access),
        app.proof("GET", "/api/v1/config", app.access),
        app.proof("GET", path, "another token"),
        app.proof("GET", path, app.access, jti="short"),
        app.proof("GET", path, app.access, iat=10**400),
        app.proof("GET", path, app.access, head={"alg": "none"}),
        app.proof("GET", path, app.access, head={"typ": "JWT"}),
        app.proof("GET", path, app.access, head={"jwk": App(shop).jwk()}),
        app.proof("GET", path, app.access)[:-4] + "AAAA",
        pack({"alg": "none", "typ": "dpop+jwt"}) + "." + pack({}) + ".",
        "",
        "a.b.c",
    ):
        check(await status(wrong) == (401, "bad_proof"), wrong)


async def test_a_wrong_clock_is_told_the_right_time(shop: Business) -> None:
    app = await App(shop).sign_in()
    app.clock = -3600
    answer = await app.send("GET", "/me")
    check(answer.status_code == 401 and answer.json()["error"] == "clock_is_off", answer.text)
    import time

    app.clock += answer.json()["server_time"] - (time.time() + app.clock)
    check((await app.send("GET", "/me")).status_code == 200)


async def test_a_lost_answer_to_a_renewal_costs_nothing(shop: Business) -> None:
    app = await App(shop).sign_in()
    first, second = (await app.renew()).json(), (await app.renew()).json()  # the first answer never arrived
    check(first["refresh_token"] == second["refresh_token"] == app.refresh)
    app.take(second)
    check((await app.send("GET", "/me")).status_code == 200)


async def test_claude_and_the_apps_cannot_use_each_others_tokens(shop: Business) -> None:
    app = await App(shop).sign_in()
    check((await shop.rpc("tools/list", token=app.access)).status_code == 401)
    app.access = shop.token
    check((await app.send("GET", "/me")).status_code == 401)
    check((await shop.swap_refresh(app.refresh)).status_code == 400)
    app.refresh = shop.refresh
    check((await app.renew()).status_code == 400)


async def test_the_web_sign_in_does_not_open_the_api(shop: Business) -> None:
    check((await shop.web.get("/home")).status_code == 200)
    answer = await shop.web.get("/api/v1/me", headers={"X-App-Version": "android/1"})
    check(answer.status_code == 401, answer.text)
    answer = await shop.web.get("/api/v1/export", headers={"X-App-Version": "android/1"})
    check(answer.status_code == 401, answer.text)


async def test_a_browser_session_brings_the_check_against_other_sites(shop: Business) -> None:
    app = await App(shop).sign_in()
    body = {"version": 0, "name": "Ann"}

    def signed(cookie: str = "", method: str = "PUT") -> dict[str, str]:
        headers = {"Authorization": "DPoP " + app.access, "DPoP": app.proof(method, path, app.access)}
        return headers | {"X-App-Version": app.version} | ({"Cookie": cookie} if cookie else {})

    path = f"/api/v1/customers/{uuid4()}"
    for cookie in (f"session={shop.web.cookies['session']}", "other=1; session=anything"):
        answer = await app.http.put(path, json=body, headers=signed(cookie))
        check(answer.status_code == 403, cookie, answer.status_code, answer.text)
        app.http.cookies.clear()  # a refused browser keeps its session; the app starts without one
    for cookie in ("", "other=1", "csrf=" + "x" * 32):
        path = f"/api/v1/customers/{uuid4()}"
        answer = await app.http.put(path, json=body, headers=signed(cookie))
        check(answer.status_code == 200, cookie, answer.status_code, answer.text)
    path = f"/api/v1/files/{uuid4()}"
    for method in ("PUT", "DELETE"):
        answer = await app.http.request(method, path, headers=signed("session=anything", method))
        check(answer.status_code == 403 and answer.json()["error"] == "from_a_browser", answer.text)
        app.http.cookies.clear()
        answer = await app.http.request(method, path, headers=signed("", method))
        check(answer.status_code != 403, method, answer.status_code, answer.text)
    form = {"client_id": app.client, "grant_type": "refresh_token", "refresh_token": app.refresh}
    headers = {"DPoP": app.proof("POST", "/app/token"), "X-App-Version": app.version}
    answer = await app.http.post("/app/token", data=form, headers=headers | {"Cookie": "session=anything"})
    check(answer.status_code == 403, answer.text)
    app.http.cookies.clear()
    check((await app.renew()).status_code == 200)


async def test_every_kind_of_app_gets_a_link_that_leads_back(shop: Business) -> None:
    """The three addresses a build can ask for, and the page a phone shows when it did not open the app itself."""
    from django.template.loader import render_to_string

    def links(url: str) -> tuple[str, str]:
        scheme, _, rest = url.partition(":")
        page = render_to_string("api/leave.html", {"url": url, "scheme": scheme, "rest": rest})
        found = re.search(r'content="0;url=([^"]+)"', page), re.search(r'class="button" href="([^"]+)"', page)
        return unescape(found[0][1]), unescape(found[1][1])  # type: ignore[index]

    for url in ("https://a.example/app/back?code=x&state=y", "http://127.0.0.1:53111/back?code=x&state=y"):
        check(links(url) == (url, url), links(url))
    own = "com.example.app:/back?code=x&state=y"
    check(
        links(own)
        == (own, "intent:/back?code=x&state=y#Intent;scheme=com.example.app;package=com.example.app;end")
    )

    page = (await shop.web.get("/app/back?code=x&state=y")).text
    package = "com.mehzsolution.businessconnector"
    check(
        f"intent://back?code=x&amp;state=y#Intent;scheme={package};package={package};end" in page,
        page,
    )


async def test_removing_a_device_ends_it_and_the_web_sign_ins(shop: Business) -> None:
    phone, pc = await App(shop).sign_in(), await App(shop, "windows").sign_in()
    await pc.do("POST", f"/devices/{phone.device_id}/remove")
    check((await phone.send("GET", "/me")).status_code == 401 and (await phone.renew()).status_code == 400)
    check((await pc.send("GET", "/me")).status_code == 200)
    check((await shop.web.get("/home")).status_code == 302)  # a lost phone may hold a web sign-in too
    check([d["name"] for d in (await pc.do("GET", "/devices"))["devices"]] == [f"{shop.name}'s windows"])


def iphone(shop: Business, monkeypatch: pytest.MonkeyPatch, way_back: str) -> App:
    monkeypatch.setitem(BACK, "ios", way_back)
    app = App(shop, "ios", approves=False)
    app.approval_key = app.key  # both keys of an iPhone are of the same kind
    return app


async def test_an_iphone_signs_in_and_approves(shop: Business, monkeypatch: pytest.MonkeyPatch) -> None:
    app = await iphone(shop, monkeypatch, BACK["android"]).sign_in()
    me = await app.do("GET", "/me")
    check(me["device"]["platform"] == "ios" and me["device"]["can_approve"], me)
    issued = await (await app.ready()).issue(await app.draft())
    check(issued["number"], issued)
    page = await shop.web.get("/account")
    check("iPhone" in page.text, page.text)


async def test_the_short_way_back_of_an_iphone_is_only_for_developers(
    shop: Business, monkeypatch: pytest.MonkeyPatch
) -> None:
    short = f"{shop.settings.ios_bundle}:/back"
    check((await iphone(shop, monkeypatch, short).start()).status_code == 400)
    monkeypatch.setitem(shop.settings.__dict__, "android_debug_return", True)
    check((await iphone(shop, monkeypatch, short).start()).status_code == 400)
    monkeypatch.setitem(shop.settings.__dict__, "ios_debug_return", True)
    app = iphone(shop, monkeypatch, short)
    done = await app.post(await app.type_password(await app.start()), "/app/allow", choice="allow")
    check("intent:" not in done.text, done.text)  # only Android understands such a link
    code = re.search(rf'content="0;url={short}\?code=([^&"]+)', done.text)
    check(code is not None, done.text)
    check((await app.swap(code[1])).status_code == 200)  # type: ignore[index]


async def test_iphones_are_told_which_app_may_end_a_sign_in(
    shop: Business, monkeypatch: pytest.MonkeyPatch
) -> None:
    place = "/.well-known/apple-app-site-association"
    check((await shop.web.get(place)).json() == {"webcredentials": {"apps": []}})
    monkeypatch.setitem(shop.settings.__dict__, "ios_team", "A1B2C3D4E5")
    answer = await shop.web.get(place)
    check(answer.headers["content-type"] == "application/json", answer.headers)
    check(answer.json() == {"webcredentials": {"apps": ["A1B2C3D4E5.com.mehzsolution.businessconnector"]}})


async def test_an_old_app_is_asked_to_update_and_nothing_starts(shop: Business) -> None:
    app = await App(shop).sign_in()
    for version in ("android/0", "", "iphone/9", "android/x"):
        answer = await app.send(
            "PUT",
            f"/customers/{uuid4()}",
            {"version": 0, "name": "Nobody"},
            headers={"X-App-Version": version},
        )
        check(answer.status_code == 426 and answer.json()["error"] == "update_needed", version, answer.text)
    check([c for c in await app.changes() if c["kind"] == "customer"] == [])


async def test_strangers_are_limited_with_and_without_a_version(
    shop: Business, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(shop.settings.__dict__, "page_rate", 5)
    for number, headers in enumerate(({}, {"X-App-Version": "android/1"})):
        there = httpx.ASGITransport(app=shop.app, client=(f"10.9.9.{number}", 1))
        async with httpx.AsyncClient(transport=there, base_url=ORIGIN, headers=headers) as stranger:
            codes = [(await stranger.get("/api/v1/me")).status_code for _ in range(12)]
        check(codes[-1] == 429 and codes.count(429) >= 5, codes)


async def test_a_removed_device_is_out_even_with_a_token_that_is_left(
    shop: Business, database: dict[str, str]
) -> None:
    app = await App(shop).sign_in()
    with psycopg.connect(database["admin"].rsplit("/", 1)[0] + "/" + database["name"]) as conn:
        conn.execute("UPDATE api_device SET removed_at = now() WHERE id = %s", (app.device_id,))
    check((await app.send("GET", "/me")).status_code == 401)


async def test_one_device_cannot_flood(shop: Business) -> None:
    app = await App(shop).sign_in()
    shop.parts.limits._seen["device", app.device_id] = (-10_000.0, __import__("time").monotonic())
    answer = await app.send("GET", "/me")
    check(answer.status_code == 429 and answer.json()["error"] == "too_many_requests", answer.text)


# A lost phone


async def test_recovery_codes_are_shown_once_and_work_once(shop: Business) -> None:
    from connector.models import User

    page = await shop.web.get("/account")
    check("You have none yet" in page.text)
    done = await shop_prove(shop, "/account/codes")
    codes = [part.split("</code>")[0] for part in done.text.split("<li><code>")[1:]]
    check(len(codes) == 8 and all(len(code) == 24 for code in codes), codes)
    check(codes[0] not in (await shop.web.get("/account")).text)
    user = await in_thread(User.objects.get, email=shop.email)
    use = shop.parts.apps.use_recovery_code
    check(await in_thread(use, user, codes[0].upper().replace("-", " ")))
    check(not await in_thread(use, user, codes[0]))
    await shop_prove(shop, "/account/codes")
    check(not await in_thread(use, user, codes[1]))  # new codes end the old ones


async def test_recovery_needs_the_password_and_a_fresh_code_again(shop: Business) -> None:
    for path, more in (("/account/codes", {}), ("/account/contact", {"contact": "ann@example.test"})):
        answer = await shop.form(path, page="/account", password=WRONG, code="000000", **more)
        check(answer.status_code == 401 and "is not right" in answer.text, path)
    done = await shop_prove(shop, "/account/contact", contact="ann@example.test")
    check('value="ann@example.test"' in done.text)


async def shop_prove(shop: Business, path: str, page: str = "/account", **fields: str) -> Any:
    import pyotp
    from conftest import PASSWORD

    await shop.forget_code()
    typed = {"password": PASSWORD, "code": pyotp.TOTP(shop.secret).now()}
    answer = await shop.form(path, page=page, **typed, **fields)
    check(answer.status_code == 200, path, answer.status_code, answer.text)
    return answer


def test_the_thumbprint_follows_the_standard() -> None:
    """The example of RFC 7638 is an RSA key; this one is the EC example of RFC 9449, section 6.1."""
    from api.access import thumbprint

    key = {
        "kty": "EC",
        "x": "l8tFrhx-34tV3hRICRDY9zCkDlpBhF42UQUfWVAWBFs",
        "y": "9VE4jf_Ok_o64zbTTlcuNJajHmt6v9TDVrU0CdvGRDA",
        "crv": "P-256",
    }
    check(thumbprint(key) == "0ZcOCORZNYy-DWpqq30jZyJGHTN0d2HglBV3uiguA4I", thumbprint(key))
    check(
        b64(hashlib.sha256(b"").digest()) == base64.urlsafe_b64encode(hashlib.sha256(b"").digest()).decode()[:43]
    )
