"""The checks added 2026-12-23: what their pages hand out, and what a found account shows."""
import asyncio
import json
from pathlib import Path

import pytest

from helpers import patch_accounts
from services import email_accounts
from services.email_accounts import _detail
from services.mailbox_service import MailboxResult

ANSWERS = json.loads((Path(__file__).parent / "data" / "email_check_answers.json").read_text(encoding="utf-8"))


def _details(check_id, data):
    [check] = email_accounts.find_checks([check_id])
    return {k: v for k, v in ((label, _detail(data, path)) for label, path in check.spec["details"].items())
            if v is not None}


@pytest.mark.parametrize("check_id,page,value", [
    ("asana", "{&quot;xsrfToken&quot;:&quot;a1b2:1798&quot;}", "a1b2:1798"),
    ("halfords", '<input type="hidden" class="js-input" name="csrf_token" id="x" value="T0k=" />', "T0k="),
    ("naturabuy", '<input type="hidden" name="guard" value="g1">', "g1"),
])
def test_the_pages_token_is_found(check_id, page, value):
    import re
    [check] = email_accounts.find_checks([check_id])
    [step] = check.spec["tokens"].values()
    assert re.search(step["pattern"], page).group(1) == value


def test_sign_in_methods_are_in_words():
    assert _details("asana", ANSWERS["asana"]["registered"][1]) == {"Signs in with": ["Google"]}
    both = {"supported_flows": [{"type": "password"}, {"type": "oauth_sso", "providerId": "microsoft"}]}
    assert _details("asana", both) == {"Signs in with": ["password", "Microsoft"]}
    assert _details("wayfair", ANSWERS["wayfair"]["registered"][1]) == {
        "Signs in with": ["email", "password", "email link"], "Marketing emails": True}


def test_allen_shows_the_accounts_masked_phone():
    assert _details("allen", ANSWERS["allen"]["registered"][1]) == {"Phone (masked)": "98****0000"}
    assert _details("allen", {"reason": "OK", "data": {"identities": [{"identity_type": "EMAIL"}]}}) == {}


@pytest.mark.parametrize("email,status,expected", [
    ("Jane@yahoo.com", "found", email_accounts.REGISTERED),
    ("jane@aol.com", "not_found", email_accounts.NOT_REGISTERED),
    ("j@yahoo.com", "skipped", email_accounts.SKIPPED),
    ("jane@gmail.com", None, email_accounts.SKIPPED),
])
def test_yahoo_asks_only_about_its_own_addresses(monkeypatch, email, status, expected):
    asked = []

    def finder(domain):
        async def ask(local, http):
            asked.append(f"{local}@{domain}")
            return [MailboxResult("Yahoo", asked[-1], status)]
        return ask
    patch_accounts(monkeypatch, "YAHOO_DOMAINS", {d: finder(d) for d in ("yahoo.com", "aol.com")})
    assert asyncio.run(email_accounts.yahoo(email, None)).status == expected
    assert asked == ([email.lower()] if status else [])


def test_siriusxm_mints_a_token_then_reads_the_masked_hints():
    from tests.test_email_accounts import FakeClient, _response
    def route(method, url, asked, form):
        if "/device/v1/devices" in url:
            assert method == "POST"
            return _response(200, {"deviceId": "d1", "grant": "DEVGRANT"})
        if "/sessions/anonymous" in url:
            assert (asked or {}) in ({}, None) and method == "POST"
            return _response(200, {"accessToken": "ANON"})
        assert "/identity/v1/identities/status" in url and "handle=" in url
        return _response(200, {"identityId": "i1", "hasPassword": True, "hasPasskey": False,
                               "contactOptions": [{"type": "EMAIL", "maskedValue": "j******@gmail.com"},
                                                  {"type": "PHONE", "maskedValue": "***-***-5039"}]})
    client = FakeClient(route)
    answer = asyncio.run(email_accounts.siriusxm("john@gmail.com", client))
    assert answer.status == email_accounts.REGISTERED
    assert answer.details == {"Email (masked)": "j******@gmail.com", "Phone (masked)": "***-***-5039",
                              "Signs in with": ["password", "email code", "phone code"]}
    # a bearer token is carried on the status call
    assert any(q["headers"].get("Authorization") == "Bearer ANON" for q in client.asked)


def test_siriusxm_unknown_handle_is_not_registered_and_odd_is_unknown():
    from tests.test_email_accounts import FakeClient, _response
    def mk(status, body):
        def route(method, url, asked, form):
            if "/device/v1/devices" in url:
                return _response(200, {"grant": "DEVGRANT"})
            if "/sessions/anonymous" in url:
                return _response(200, {"accessToken": "ANON"})
            return _response(status, body)
        return FakeClient(route)
    gone = asyncio.run(email_accounts.siriusxm("nobody@gmail.com",
            mk(404, {"code": "userServices.identity.identityDoesNotExist"})))
    assert gone.status == email_accounts.NOT_REGISTERED
    [check] = email_accounts.find_checks(["siriusxm"])
    odd = asyncio.run(email_accounts._ask(check, "x@gmail.com", mk(200, {"somethingElse": True})))
    assert odd.status == email_accounts.ERROR


def test_samsclub_reads_the_login_options_hints():
    from tests.test_email_accounts import FakeClient, _response
    reg = {"data": {"getLoginOptions": {"loginOptions": {
        "loginId": "jane@gmail.com", "canUsePassword": True, "canUsePhoneOTP": True, "canUseEmailOTP": True,
        "loginPhoneLastFour": "7810", "maskedPhoneNumberDetails": {"loginPhoneLastFour": "7810", "countryCode": "1", "isoCountryCode": "US"},
        "loginMaskedEmailId": None, "signInPreference": "CHOICE", "loginPreference": "CHOICE",
        "hasPasskeyOnProfile": False, "prefillData": {"firstName": "Jane", "lastName": "Doe"}}, "errors": []}}}
    free = {"data": {"getLoginOptions": {"loginOptions": {
        "canUsePassword": False, "canUsePhoneOTP": False, "canUseEmailOTP": False, "loginPhoneLastFour": None,
        "signInPreference": "CREATE", "loginPreference": "CREATE_BLOCK", "prefillData": None}, "errors": []}}}

    def mk(payload):
        def route(method, url, asked, form):
            if "graphql" in url:
                assert method == "POST" and asked["variables"]["input"]["loginIdType"] == "EMAIL"
                return _response(200, payload)
            return _response(200, "<html></html>")        # the warm-up page
        return FakeClient(route)
    a = asyncio.run(email_accounts.samsclub("jane@gmail.com", mk(reg)))
    assert a.status == email_accounts.REGISTERED
    assert a.details == {"Name": "Jane Doe", "Phone (masked)": "+1 \u2022\u2022\u2022\u2022\u2022\u20227810", "Phone country": "US",
                         "Signs in with": ["password", "phone code", "email code"]}
    assert asyncio.run(email_accounts.samsclub("nobody@gmail.com", mk(free))).status == email_accounts.NOT_REGISTERED
    # one call, no page before it
    client = mk(reg)
    asyncio.run(email_accounts.samsclub("jane@gmail.com", client))
    assert [asked["method"] for asked in client.asked] == ["POST"]


def test_walmart_is_asked_on_its_own_host_and_reads_the_same_hints():
    from tests.test_email_accounts import FakeClient, _response

    def options(**changed):
        return {"data": {"getLoginOptions": {"loginOptions": {
            "canUsePassword": False, "canUsePhoneOTP": False, "canUseEmailOTP": True, "loginPhoneLastFour": None,
            "signInPreference": "PASSWORD", "loginPreference": "CHOICE", "prefillData": None,
            "residencyRegion": {"residencyCountryCode": "US"}, **changed},
            "errors": [{"code": "FYP_REQUIRED"}]}}}
    client = FakeClient(lambda *a: _response(200, options(loginPhoneLastFour="7810",
                                                          maskedPhoneNumberDetails={"countryCode": "1", "isoCountryCode": "US"})))
    a = asyncio.run(email_accounts.walmart("test@gmail.com", client))
    assert a.status == email_accounts.REGISTERED and a.details["Phone (masked)"].endswith("7810")
    assert a.details["Signs in with"] == ["email code"] and a.details["Country"] == "US"
    [asked] = client.asked
    assert asked["url"].startswith("https://identity.walmart.com/") and asked["headers"]["tenant-id"] == "elh9ie"
    assert "samsclub" not in str(asked)
    free = FakeClient(lambda *a: _response(200, options(signInPreference="CREATE", loginPreference="CREATE")))
    assert asyncio.run(email_accounts.walmart("nobody@gmail.com", free)).status == email_accounts.NOT_REGISTERED
    # an answer without the options says nothing
    [check] = email_accounts.find_checks(["walmart"])
    none = FakeClient(lambda *a: _response(200, {"data": {"getLoginOptions": None}}))
    assert asyncio.run(email_accounts._ask(check, "x@gmail.com", none)).status == email_accounts.ERROR


def test_trocvelo_reads_the_pages_token_and_asks_elsewhere_when_challenged(monkeypatch):
    import base64
    from tests.test_email_accounts import FakeClient, _response
    padded = "a" * 24 + base64.urlsafe_b64encode(b"the-token").decode().rstrip("=") + "b" * 48
    page = ('self.__next_f.push([1,"{\\"apiCsrfToken\\":\\"' + padded + '\\",\\"routeIdentifier\\":\\"r1\\",'
            '\\"clientIp\\":\\"192.0.2.1\\"}"])')

    def site(exists):
        return FakeClient(lambda method, url, *a: _response(200, {"exists": exists} if "check_email" in url else page))
    client = site(True)
    assert asyncio.run(email_accounts.trocvelo("jane@gmail.com", client)).status == email_accounts.REGISTERED
    assert client.asked[-1]["headers"]["token-signature"] == "the-token"
    assert client.asked[-1]["json"] == {"email": "jane@gmail.com"}
    assert client.asked[-1]["headers"]["Accept"] == "application/json"
    challenged = FakeClient(lambda *a: _response(403, "<title>Just a moment...</title>"))
    patch_accounts(monkeypatch, "BrowserClient", lambda *, timeout, proxy: site(False))
    patch_accounts(monkeypatch, "other_addresses", lambda count: ["one"])
    assert asyncio.run(email_accounts.trocvelo("jane@gmail.com", challenged)).status == email_accounts.NOT_REGISTERED
    patch_accounts(monkeypatch, "other_addresses", lambda count: [])
    [check] = email_accounts.find_checks(["trocvelo"])
    assert asyncio.run(email_accounts._ask(check, "x@gmail.com", challenged)).status == email_accounts.ERROR


def test_samsclub_asks_other_addresses_at_once_when_this_one_is_turned_down(monkeypatch):
    from tests.test_email_accounts import FakeClient, _response
    from utils.browser_client import RequestError
    px = {"appId": "PXsLC3j22K", "redirectUrl": "/blocked"}
    reg = {"data": {"getLoginOptions": {"loginOptions": {"canUsePassword": True, "signInPreference": "CHOICE",
           "loginPreference": "CHOICE", "loginPhoneLastFour": "7810"}, "errors": []}}}
    turned_down = FakeClient(lambda *asked: _response(412, px))
    used = []

    def refuse(*asked):
        raise RequestError("no route")
    answers = {"one": lambda *a: _response(412, px), "two": refuse, "three": lambda *a: _response(200, reg)}

    def through(*, timeout, proxy):
        used.append(proxy)
        return FakeClient(answers[proxy])
    patch_accounts(monkeypatch, "BrowserClient", through)
    patch_accounts(monkeypatch, "other_addresses", lambda count: ["one", "two", "three"][:count])
    a = asyncio.run(email_accounts.samsclub("jane@gmail.com", turned_down))
    assert a.status == email_accounts.REGISTERED and a.details["Phone (masked)"].endswith("7810")
    # the proxy pool is asked first (the direct connection is flagged now); a clean session answers,
    # so the direct client is never used
    assert used == ["one", "two", "three"] and len(turned_down.asked) == 0

    # every address turned down, or none to ask through: couldn't tell, never "not registered"
    for others in (["one", "two"], []):
        used.clear()
        patch_accounts(monkeypatch, "other_addresses", lambda count, others=others: others)
        blocked = asyncio.run(email_accounts._ask(email_accounts.find_checks(["samsclub"])[0], "jane@gmail.com",
                                                  turned_down))
        assert blocked.status == email_accounts.ERROR and "bot check" in blocked.reason
        assert len(used) == 2 * len(others)


def test_other_addresses_are_the_saved_proxies_in_new_sessions(monkeypatch, tmp_path):
    from services import proxy_pool
    saved = tmp_path / "proxies.txt"
    monkeypatch.setattr(proxy_pool, "PROXY_FILE", saved)
    assert proxy_pool.other_addresses(3) == []      # none saved, pool off
    saved.write_text("# mine\nhttp://user-session-ab12cd34:pw@one:8080\n", encoding="utf-8")
    urls = proxy_pool.other_addresses(3)
    assert len(set(urls)) == 3 and all(u.startswith("http://user-session-") and u.endswith(":pw@one:8080") for u in urls)


def test_cli_proxies_flag_is_parsed_out_of_the_args():
    from services.email_accounts.tools import _pop_proxies
    assert _pop_proxies(["check", "a@b.com"]) == (["check", "a@b.com"], None)
    assert _pop_proxies(["check", "a@b.com", "--proxies"]) == (["check", "a@b.com"], "")
    # a real file path is taken as the source; a bare word stays a site filter
    assert _pop_proxies(["check", "a@b.com", "--proxies", "assets/proxies.txt"]) == (["check", "a@b.com"], "assets/proxies.txt")
    assert _pop_proxies(["check", "a@b.com", "--proxies", "gravatar"]) == (["check", "a@b.com", "gravatar"], "")


def test_a_blocked_fingerprint_is_retried_with_others(monkeypatch):
    from services.email_accounts import runner

    [check] = email_accounts.find_checks(["victoriassecret"])
    assert check.elsewhere and len(set(check.fingerprints)) == len(check.fingerprints) >= check.elsewhere
    used = []

    class Client:
        def __init__(self, **kwargs):
            used.append(kwargs["impersonate"])

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    async def run(email, client):
        return "answer"

    monkeypatch.setattr(runner, "BrowserClient", Client)
    monkeypatch.setattr(runner, "other_addresses", lambda n: ["http://p:1"] * n)
    monkeypatch.setattr(check, "run", run)
    assert asyncio.run(runner._elsewhere_run(check, "a@b.co", ValueError())) == "answer"
    assert sorted(used) == sorted(check.fingerprints)


def test_nytimes_sign_in_step_is_read():
    from services.nytimes_accounts import read

    assert read('{"data": {"further_action": "show-register"}}').status == "not_registered"
    answer = read('{"data": {"further_action": "show-new-regilite"}}')
    assert answer.status == "registered" and answer.details == {"Signs in with": ["email only (no password set)"]}


def test_edx_is_not_asked_while_its_lookup_is_closed():
    from tests.test_email_accounts import FakeClient, _response

    [check] = email_accounts.find_checks(["edx"])
    closed = FakeClient(lambda *a: _response(403, "<h1>Sorry, you have been blocked</h1>"))
    assert asyncio.run(check.run("a@b.co", closed)).status == "skipped"
