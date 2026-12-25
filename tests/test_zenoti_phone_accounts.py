"""Zenoti consumer booking lookups: anonymous initialization, then phone matching.

Response fields follow the public booking sites; profiles and tokens are synthetic.
"""
import asyncio
import json
from urllib.parse import parse_qs, urlsplit

import pytest

from helpers import patch_accounts
from services import phone_accounts
from services.email_accounts import ERROR, NOT_REGISTERED, REGISTERED, SKIPPED
from tests.test_email_accounts import FakeClient, _response

CHECKS = ("european_wax_center", "handandstone")


def _client(payload, status=200, bootstrap=None):
    if bootstrap is None:
        bootstrap = {"d": json.dumps({"webApiUrl": "https://apiamrs99.zenoti.com/",
                                      "webApiToken": "AN:synthetic-booking-token"})}

    def route(method, url, body, form):
        return _response(200, bootstrap) if method == "POST" else _response(status, payload)

    return FakeClient(route)


def _run(check_id, client, number="+12125550100"):
    [check] = phone_accounts.find_checks([check_id])
    return asyncio.run(phone_accounts._ask(check, number, client))


@pytest.mark.parametrize("check_id", CHECKS)
def test_phone_lookup_obtains_its_own_anonymous_token_and_returns_the_username(check_id):
    client = _client({"Success": True, "NumOfMatches": 1, "MatchedWith": 2,
                      "ActualUserName": "tester@example.test", "hasZenotiCreds": True,
                      "IsAccountSuspended": False, "IsAccountLockedOut": False, "error": None})
    answer = _run(check_id, client)
    assert answer.status == REGISTERED
    assert answer.details == {"Account": "tester@example.test", "Matches": 1, "Has password": True,
                              "Suspended": False, "Locked": False}
    # One anonymous initialization and one read. No sign-in, code, booking or contact upload.
    init, lookup = client.asked
    portal = "waxcenter" if check_id == "european_wax_center" else "handandstone"
    assert init["method"] == "POST"
    assert init["url"] == f"https://{portal}.zenoti.com/WebStore/NgWebstoreNew.aspx/WebStoreAppInit"
    assert init["json"] == {"centerId": ""}
    assert init["headers"]["Authorization"] == "bearer undefined"
    assert lookup["method"] == "GET" and lookup["json"] is None and lookup["form"] is None
    parts = urlsplit(lookup["url"])
    assert parts.scheme == "https" and parts.netloc == "apiamrs99.zenoti.com"
    assert parts.path == "/api/Catalog/Guests/CheckUserName"
    assert parse_qs(parts.query) == {"UserName": ["2125550100"], "LoginSource": ["0"]}
    assert lookup["headers"]["Authorization"] == "bearer AN:synthetic-booking-token"


@pytest.mark.parametrize("check_id", CHECKS)
def test_successful_empty_phone_lookup_says_no_account(check_id):
    answer = _run(check_id, _client({"Success": True, "NumOfMatches": 0, "MatchedWith": 0, "error": None}))
    assert answer.status == NOT_REGISTERED and answer.details == {}


@pytest.mark.parametrize("check_id", CHECKS)
@pytest.mark.parametrize("status, payload", [
    (200, {"Success": False, "NumOfMatches": 0, "MatchedWith": 0}),
    (200, {"Success": True, "NumOfMatches": 0, "MatchedWith": 0, "error": "Lookup unavailable"}),
    (200, {"Success": True, "NumOfMatches": 1, "MatchedWith": 1}),  # a numeric username, not a phone
    (200, {"Success": True, "NumOfMatches": False, "MatchedWith": 0}),
    (200, {}), (200, "not json"),
    (403, {"Success": True, "NumOfMatches": 0, "MatchedWith": 0}),
    (429, {"Success": True, "NumOfMatches": 0, "MatchedWith": 0}),
])
def test_failures_and_non_phone_matches_never_mean_no_account(check_id, status, payload):
    assert _run(check_id, _client(payload, status)).status == ERROR


@pytest.mark.parametrize("check_id", CHECKS)
@pytest.mark.parametrize("bootstrap", [
    {"d": json.dumps({"webApiUrl": "https://api.evil.test/", "webApiToken": "AN:synthetic-booking-token"})},
    {"d": json.dumps({"webApiUrl": "https://apiamrs99.zenoti.com.evil.test/",
                       "webApiToken": "AN:synthetic-booking-token"})},
    {"d": json.dumps({"webApiUrl": "https://apiamrs99.zenoti.com/"})},
    "not json",
])
def test_missing_bootstrap_values_or_an_unrelated_api_host_stop_before_the_lookup(check_id, bootstrap):
    client = _client({}, bootstrap=bootstrap)
    assert _run(check_id, client).status == ERROR
    assert len(client.asked) == 1


@pytest.mark.parametrize("check_id", CHECKS)
def test_other_numbering_regions_are_skipped_before_initialization(check_id):
    client = _client({})
    assert _run(check_id, client, "+380501234567").status == SKIPPED
    assert not client.asked


def _zenoti_ids(module):
    return tuple(sorted(c.id for c in module.all_checks()
                        if c.spec and "Catalog/Guests/CheckUserName" in (c.spec.get("request") or {}).get("url", "")))


ALL_PHONE_ZENOTI = _zenoti_ids(phone_accounts)


@pytest.mark.parametrize("check_id", ALL_PHONE_ZENOTI)
def test_every_zenoti_phone_store_inits_on_its_own_host_and_classifies(check_id):
    [check] = phone_accounts.find_checks([check_id])
    host = urlsplit(check.spec["tokens"]["init"]["url"]).netloc
    reg = _client({"Success": True, "NumOfMatches": 1, "MatchedWith": 2,
                   "ActualUserName": "x@y.test", "error": None})
    answer = asyncio.run(phone_accounts._ask(check, "+12125550100", reg))
    assert answer.status == REGISTERED and answer.details["Account"] == "x@y.test"
    assert reg.asked[0]["url"] == f"https://{host}/WebStore/NgWebstoreNew.aspx/WebStoreAppInit"
    no = _client({"Success": True, "NumOfMatches": 0, "MatchedWith": 0, "error": None})
    assert asyncio.run(phone_accounts._ask(check, "+12125550100", no)).status == NOT_REGISTERED


def test_a_gated_zenoti_store_stays_out_of_a_full_search_until_its_setting_is_on(monkeypatch):
    gated = [c for c in phone_accounts.all_checks() if (c.spec or {}).get("gated_by") == "ZENOTI_ALL_STORES"]
    assert gated, "expected gated Zenoti stores"
    from services import email_accounts
    patch_accounts(monkeypatch, "get_setting", lambda key, default=None: default)
    assert not email_accounts.gate_ok(gated[0])          # off by default
    patch_accounts(monkeypatch, "get_setting",
                        lambda key, default=None: "true" if key == "ZENOTI_ALL_STORES" else default)
    assert email_accounts.gate_ok(gated[0])              # on when the toggle is set


@pytest.mark.parametrize("check_id", ["european_wax_center", "zenoti_massageheights"])
def test_every_zenoti_email_store_inits_on_its_own_host_and_classifies(check_id):
    from services import email_accounts
    [check] = email_accounts.find_checks([check_id])
    host = urlsplit(check.spec["tokens"]["init"]["url"]).netloc

    def route(method, url, body, form):
        if method == "POST":
            return _response(200, {"d": json.dumps({"webApiUrl": "https://apiamrs99.zenoti.com/",
                                                    "webApiToken": "AN:tok"})})
        return _response(200, {"NumOfMatches": 1, "ActualUserName": "jane@x.test",
                               "hasZenotiCreds": True, "IsAccountSuspended": False})

    client = FakeClient(route)
    answer = asyncio.run(email_accounts._ask(check, "jane@x.test", client))
    assert answer.status == REGISTERED and answer.details["Account"] == "jane@x.test"
    assert client.asked[0]["url"] == f"https://{host}/WebStore/NgWebstoreNew.aspx/WebStoreAppInit"
    assert client.asked[1]["url"].startswith("https://apiamrs99.zenoti.com/api/Catalog/Guests/CheckUserName")
