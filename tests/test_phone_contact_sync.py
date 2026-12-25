"""Phone contacts use the email integrations' sessions, matching and profile readers."""
import asyncio
import hashlib

import pytest

from helpers import patch_accounts
from services import email_accounts, phone_accounts
from services.email_accounts import ERROR, REGISTERED, SKIPPED
from tests.test_email_accounts import FakeClient, _duo_assoc, _duo_client, _duo_jwt, _response, _with_settings
from utils.browser_client import BrowserResponse

PHONE = "+13125550142"


def _run(check_id, client, value=PHONE):
    [check] = phone_accounts.find_checks([check_id])
    return asyncio.run(phone_accounts._ask(check, value, client))


@pytest.fixture
def duo(monkeypatch, tmp_path):
    for name in ("CACHE", "USED", "FROZEN", "AUTO"):
        patch_accounts(monkeypatch, "DUOLINGO_" + name, tmp_path / (name.lower() + ".json"))
    patch_accounts(monkeypatch, "DUOLINGO_POLL_WAIT", 0)
    settings = {"DUOLINGO_JWT": _duo_jwt()}
    patch_accounts(monkeypatch, "get_setting", lambda key, default=None: settings.get(key, default))
    return settings


def test_duolingo_phone_upload_profile_and_cache_are_separate_from_email(duo):
    digest = email_accounts._duo_hash(PHONE)
    # A pre-existing email cache entry must not answer a phone lookup.
    email_accounts._duo_cache_put(digest, {"id": 999, "username": "email-only"})
    client, state = _duo_client(known={digest: _duo_assoc(123, "jdoe42", "John Doe")})
    answer = _run("duolingo", client)
    assert answer.status == REGISTERED and answer.details["Username"] == "jdoe42"
    assert answer.details["Name"] == "John Doe" and answer.details["Streak"] == 30
    assert answer.url == "https://www.duolingo.com/profile/jdoe42"
    [upload] = [request for request in client.asked if request["method"] == "POST"]
    assert upload["url"] == email_accounts.DUOLINGO_CONTACTS
    assert upload["json"]["contacts"] == [{"email_address": None, "phone_number": PHONE,
                                            "hashed_identifiers": [digest]}]
    assert email_accounts._duo_cache_get("phone:" + digest)["id"] == 123
    assert email_accounts._duo_cache_get(digest)["id"] == 999
    cached, _ = _duo_client(known={})
    assert _run("duolingo", cached).details == answer.details
    assert cached.asked == [] and state["posts"] == 1


def test_duolingo_unmatched_phone_is_not_proof_of_no_account(duo):
    client, _ = _duo_client(known={})
    answer = _run("duolingo", client)
    assert answer.status == ERROR and "number isn't findable" in answer.reason
    cached, _ = _duo_client(known={})
    assert _run("duolingo", cached).status == ERROR and cached.asked == []


def test_duolingo_phone_reuses_optional_automatic_session_creation(duo):
    duo.clear()
    duo["DUOLINGO_AUTOCREATE"] = "true"
    model, _ = _duo_client(known={email_accounts._duo_hash(PHONE): _duo_assoc(123, "jdoe42")})

    def answer(method, url, body, form):
        if method == "POST" and url == email_accounts.DUOLINGO_SIGNUP:
            return BrowserResponse(status_code=200, headers={"jwt": _duo_jwt(42)}, content=b'{"id":42}')
        if method == "PATCH":
            assert body["email"].endswith("@example.com")
            return _response(200, {"id": 42})
        return model.answer(method, url, body, form)

    client = FakeClient(answer)
    result = _run("duolingo", client)
    assert result.status == REGISTERED and result.details["Username"] == "jdoe42"
    assert email_accounts._duo_auto_tokens() == [_duo_jwt(42)]
    assert email_accounts._tok_id(_duo_jwt(42)) in email_accounts._duo_used()


def test_duolingo_phone_does_not_choose_between_multiple_new_associations(duo):
    uploaded = False

    def answer(method, url, body, form):
        nonlocal uploaded
        if method == "POST":
            uploaded = True
            return _response(200, {})
        return _response(200, {"associations": [_duo_assoc(1, "first"), _duo_assoc(2, "second")]
                              if uploaded else []})

    client = FakeClient(answer)
    answer = _run("duolingo", client)
    assert answer.status == ERROR and "multiple" in answer.reason
    assert email_accounts._duo_cache_get("phone:" + email_accounts._duo_hash(PHONE)) is None
    assert not any("/users/" in request["url"] for request in client.asked)


def test_concurrent_duolingo_email_and_phone_syncs_keep_their_matches(duo):
    model, _ = _duo_client(known={email_accounts._duo_hash(PHONE): _duo_assoc(123, "phone-user"),
                                email_accounts._duo_hash("jane@mail.test"): _duo_assoc(456, "email-user")})

    class SlowClient(FakeClient):
        async def request(self, *args, **kwargs):
            await asyncio.sleep(0)
            return await super().request(*args, **kwargs)

    client = SlowClient(model.answer)

    async def run():
        return await asyncio.gather(phone_accounts.duolingo(PHONE, client),
                                    email_accounts.duolingo("jane@mail.test", client))

    phone, email = asyncio.run(run())
    assert phone.details["Username"] == "phone-user" and email.details["Username"] == "email-user"


def test_fiton_phone_uses_international_digits_and_returns_the_matching_profile(monkeypatch):
    _with_settings(monkeypatch, FITON_TOKEN="Bearer shared-token")
    found = {"data": {"addressbook": [{"id": "old", "fiton": {"id": 999, "userName": "other"}},
             {"id": "1", "fiton": {"id": 123, "userName": "jdoe42", "city": "Berlin", "gender": 2,
                                   "avatar": "https://static.fitonapp.com/avatar/default_head.png"}}]}}
    client = FakeClient(lambda *a: _response(200, found))
    answer = _run("fiton", client)
    assert answer.status == REGISTERED and answer.details == {
        "Username": "jdoe42", "City": "Berlin", "Gender": "female", "FitOn ID": 123}
    [upload] = client.asked
    assert upload["url"] == email_accounts.FITON_CONTACTS
    assert upload["headers"]["Authorization"] == "Bearer shared-token"
    digest = hashlib.md5(b"13125550142").hexdigest()  # noqa: S324 - service protocol
    assert upload["json"] == {"addressbook": [{"id": "1", "hashes": [digest]}]}


@pytest.mark.parametrize("status, payload", [
    (200, {}), (200, {"data": None}), (200, {"data": {"addressbook": []}}),
    (200, {"data": {"addressbook": [{"id": "1", "fiton": None}]}}),
    (200, {"data": {"addressbook": [{"id": "1", "fiton": {}}]}}),
    (200, {"data": {"addressbook": [{"id": "other", "fiton": {"id": 999}}]}}),
    (401, {}), (403, {}), (429, {}),
])
def test_fiton_failed_hidden_or_unrelated_profiles_are_not_absent_accounts(monkeypatch, status, payload):
    _with_settings(monkeypatch, FITON_TOKEN="shared-token")
    assert _run("fiton", FakeClient(lambda *a: _response(status, payload))).status == ERROR


@pytest.mark.parametrize("check_id", ["duolingo", "fiton"])
def test_contact_checks_skip_without_credentials_and_never_self_test(duo, check_id):
    duo.clear()
    client = FakeClient(lambda *a: _response(500, ""))
    assert _run(check_id, client).status == SKIPPED and client.asked == []
    [check] = phone_accounts.find_checks([check_id])
    assert check.direct and not check.self_test
    assert asyncio.run(phone_accounts.self_test([check_id])) == {}
