"""Email finder (services/email_finder.py, routes/email_finder_routes.py) and the Yandex profile
(services/yandex_profile.py): the stream, what is saved and what becomes identifiers and cards,
how each Yandex answer is read (the country block included), and that the operator's Yandex
session is used only when ticked, only toward Yandex, never through a proxy. No network."""
import asyncio
import json

import httpx
import pytest

from services import email_finder, mailbox_service as m, yandex_profile as ya
from services.entities import extract_entities
from services.investigations.cards import build_cards
from utils.browser_client import BrowserResponse
from utils.config import update_env
from utils.stream_reducers import reduce_email_finder


def resp(status=200, body=None, content_type="application/json"):
    content = body.encode() if isinstance(body, str) else json.dumps(body).encode()
    return BrowserResponse(status_code=status, headers=httpx.Headers({"content-type": content_type}), content=content)


class FakeHttp:
    """Answers by URL; records each request with the client that sent it."""
    def __init__(self, routes, name="shared", log=None):
        self.routes, self.name = routes, name
        self.calls = log if log is not None else []

    async def request(self, method, url, **kwargs):
        self.calls.append((self.name, method, url, kwargs))
        for part, answer in self.routes:
            if part in url:
                return answer(method, url, kwargs) if callable(answer) else answer
        raise AssertionError(f"unexpected request {method} {url}")

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return None


REAL_MUSIC = {"invocationInfo": {"req-id": "1"}, "result": {
    "uid": 123456789, "login": "ivan.petrov", "fullName": "Иван Петров", "publicId": "abcdefghijklmnopqrstuvwxyz",
    "verified": False, "sex": "male",
    "socialProfiles": [{"provider": "vkontakte", "username": "ivpetrov", "addresses": ["https://vk.com/ivpetrov"]}],
    "statistics": {"likedUsers": 0, "likedByUsers": 2, "hasTracks": True, "likedArtists": 14, "likedAlbums": 3}}}
STAND_IN = {"invocationInfo": {"req-id": "1"}, "result": {"uid": 0, "login": "test", "name": "Иван",
                                                          "displayName": "Иван Иванов", "fullName": "Иван Иванов"}}


# ---------------------------------------------------------------------------
# Reading Yandex's answers
# ---------------------------------------------------------------------------

def test_music_profile_is_read():
    status, fields, note = ya.read_music_user(200, REAL_MUSIC)
    assert status == "read" and not note
    assert fields["uid"] == "123456789" and fields["name"] == "Иван Петров" and fields["gender"] == "male"
    assert fields["public_id"] == "abcdefghijklmnopqrstuvwxyz" and "https://vk.com/ivpetrov" in fields["links"]
    assert fields["music"] == {"has_tracks": True, "liked_artists": 14, "liked_albums": 3, "liked_by_users": 2}


@pytest.mark.parametrize("status,body,expected", [
    (200, STAND_IN, "blocked"),     # outside Yandex Music's countries: a made-up profile, never shown
    (451, {"error": {"name": "Unavailable For Legal Reasons", "message": ""}}, "blocked"),
    (403, {"error": {"name": "ownerOtherwiseUserBindingError", "message": "owner must have music sid"}}, "empty"),
    (502, "<html>bad gateway</html>", "error"),
])
def test_music_answers_that_are_not_a_profile(status, body, expected):
    got, fields, note = ya.read_music_user(status, body if isinstance(body, dict) else None)
    assert got == expected and fields == {}
    if expected == "blocked":
        assert "Russia" in note and "VPN" in note


def test_messenger_search_takes_only_the_exact_login():
    body = {"data": {"users_and_chats": {"items": [
        {"matches": {"nickname": ["ivan.petrov2"]}, "data": {"display_name": "Someone else", "guid": "g-2"}},
        {"matches": {"nickname": ["ivan-petrov"]}, "data": {"display_name": "Иван", "guid": "g-1", "uid": 123,
                                                            "avatar_id": "1234/abcd"}},
    ]}}}
    found = ya.read_messenger_search(body, "ivan.petrov")     # Yandex: "." and "-" are the same in a login
    assert found == {"name": "Иван", "uid": "123", "messenger_guid": "g-1",
                     "picture": "https://avatars.yandex.net/get-yapic/1234/abcd/islands-200"}
    assert ya.read_messenger_search(body, "ivan") is None
    assert ya.avatar_url("0/0-0") is None    # Yandex's default face


# ---------------------------------------------------------------------------
# The lookup: without a session, and with the operator's session
# ---------------------------------------------------------------------------

@pytest.fixture
def private(monkeypatch):
    """The client the session's requests go through: must be made direct (no proxy)."""
    made = []
    log = []

    def make(*args, **kwargs):
        made.append(kwargs)
        return FakeHttp(private_routes, "private", log)
    private_routes = []
    monkeypatch.setattr(ya, "BrowserClient", make)
    return {"routes": private_routes, "made": made, "calls": log}


def test_without_a_session_the_country_block_is_said_and_nothing_private_is_sent(private):
    update_env({ya.SESSION_KEY: "Session_id=secret"})
    try:
        http = FakeHttp([("api.music.yandex.net/users/ivan", resp(200, STAND_IN))])
        profile = asyncio.run(ya.lookup("ivan", http))
    finally:
        update_env({ya.SESSION_KEY: None})
    assert profile["session"] is False and "name" not in profile
    assert profile["sources"] == [{"name": "Yandex Music", "url": "https://music.yandex.ru/users/ivan/playlists",
                                   "status": "blocked", "note": ya.COUNTRY_NOTE}]
    assert private["calls"] == []
    assert all("Cookie" not in (kw.get("headers") or {}) for *_, kw in http.calls)


def test_ticked_without_saved_cookies_says_where_to_set_them(private):
    http = FakeHttp([("api.music.yandex.net", resp(403, {"error": {"message": "owner must have music sid"}}))])
    profile = asyncio.run(ya.lookup("ivan", http, use_session=True))
    assert profile["session"] is False and "Settings" in profile["problems"][0]
    assert profile["sources"][0]["status"] == "empty" and private["calls"] == []


def test_with_the_session_messenger_and_the_public_pages_are_read(private, monkeypatch):
    update_env({ya.SESSION_KEY: "Session_id=secret; yandexuid=1"})
    monkeypatch.setattr(ya, "read_public_page", lambda name, html: {"reviews": 7} if name == "Reviews" else {})
    messenger = {"data": {"users_and_chats": {"items": [
        {"matches": {"nickname": ["ivan.petrov"]}, "data": {"display_name": "Иван П.", "guid": "g-1",
                                                            "avatar_id": "55/xy"}}]}}}
    private["routes"] += [
        ("/playlists/list", resp(200, {"result": [{"title": "Road"}, {"title": "Gym"}]})),
        ("api.music.yandex.net/users/ivan.petrov", resp(200, REAL_MUSIC)),
        ("messenger/api/registry", resp(200, messenger)),
        ("reviews.yandex.ru/user/abcdefghijklmnopqrstuvwxyz", resp(200, "<html>reviews</html>", "text/html")),
        ("market.yandex.ru/user/", resp(200, "<html>market</html>", "text/html")),
        ("zen.yandex.ru/user/", resp(404, "", "text/html")),
    ]
    shared = FakeHttp([])
    try:
        profile = asyncio.run(ya.lookup("ivan.petrov", shared, use_session=True))
    finally:
        update_env({ya.SESSION_KEY: None})
    assert private["made"] and all(kw.get("direct") for kw in private["made"])   # never through a proxy
    assert shared.calls == []                                                     # the cookies stay private
    assert all(kw["headers"]["Cookie"] == "Session_id=secret; yandexuid=1" for *_, kw in private["calls"])
    assert all("yandex." in url for _, _, url, _ in private["calls"])
    assert profile["session"] is True and profile["name"] == "Иван Петров"         # Music first
    assert profile["messenger_guid"] == "g-1" and profile["picture"].endswith("55/xy/islands-200")
    assert profile["playlists"] == ["Road", "Gym"] and profile["pages"] == {"reviews": {"reviews": 7}}
    assert {s["name"]: s["status"] for s in profile["sources"]} == {
        "Yandex Music": "read", "Yandex Messenger": "read", "Yandex Reviews": "read",
        "Yandex Market": "empty", "Yandex Zen": "empty"}
    assert profile["url"] == "https://reviews.yandex.ru/user/abcdefghijklmnopqrstuvwxyz"
    search = next(c for c in private["calls"] if "messenger" in c[2])
    assert b'"query": "ivan.petrov"' in search[3]["content"]


# ---------------------------------------------------------------------------
# The stream, what is saved, identifiers and cards
# ---------------------------------------------------------------------------

def fake_checks(results):
    async def checks(username, provider_ids=None):
        for result in results:
            if provider_ids is None or result.provider.lower() in provider_ids:
                yield result
    return checks


def test_stream_finds_addresses_then_the_yandex_profile(monkeypatch):
    asked = {}
    monkeypatch.setattr(m, "check_mailboxes", fake_checks([
        m.MailboxResult("Yandex", "ivan@yandex.ru", m.FOUND, aliases=["ivan@ya.ru"]),
        m.MailboxResult("Microsoft", "ivan@outlook.com", m.NOT_FOUND),
        m.MailboxResult("Rambler", "ivan@rambler.ru", m.ERROR, "Timeout"),
    ]))

    async def profile(login, http, use_session=False):
        asked.update(login=login, session=use_session)
        return {"login": login, "name": "Иван", "sources": [{"name": "Yandex Music", "status": "read"}]}
    monkeypatch.setattr(ya, "lookup", profile)

    async def run():
        return [e async for e in email_finder.find("@Ivan", yandex_session=True)]
    events = asyncio.run(run())
    assert [e["event_type"] for e in events] == ["started", "mailbox_result", "mailbox_result", "mailbox_result",
                                                 "yandex_profile", "completed"]
    assert asked == {"login": "ivan", "session": True}
    assert events[-1]["data"]["found"] == 1 and events[-1]["data"]["error"] == 1

    saved = reduce_email_finder(events)
    assert [b["email"] for b in saved["mailboxes"]] == ["ivan@yandex.ru"]
    assert saved["mailbox_checks"] == {"not_found": [{"provider": "Microsoft", "domain": "outlook.com"}],
                                       "error": [{"provider": "Rambler", "domain": "rambler.ru", "reason": "Timeout"}]}
    assert saved["yandex"]["name"] == "Иван" and saved["stats"]["completed"] and saved["stats"]["errors"] == 1


def test_a_recheck_asks_only_those_providers_and_no_profile_without_yandex(monkeypatch):
    monkeypatch.setattr(m, "check_mailboxes", fake_checks([
        m.MailboxResult("Rambler", "ivan@rambler.ru", m.FOUND),
        m.MailboxResult("Yandex", "ivan@yandex.ru", m.FOUND),
    ]))
    monkeypatch.setattr(ya, "lookup", lambda *a, **k: pytest.fail("Yandex wasn't asked"))

    async def run():
        return [e async for e in email_finder.find("ivan", providers=["Rambler"])]
    events = asyncio.run(run())
    assert events[0]["data"]["providers"] == ["Rambler"]
    assert [e["data"]["email"] for e in events if e["event_type"] == "mailbox_result"] == ["ivan@rambler.ru"]


SAVED = {
    "username": "ivan",
    "mailboxes": [{"provider": "Yandex", "email": "ivan@yandex.ru", "status": "found", "aliases": ["ivan@ya.ru"]},
                  {"provider": "Posteo", "email": "ivan@posteo.net", "status": "found"}],
    "mailbox_checks": {"not_found": [{"provider": "Runbox", "domain": "runbox.com"}],
                       "error": [{"provider": "Rambler", "domain": "rambler.ru", "reason": "Timeout"}]},
    "yandex": {"login": "ivan", "name": "Иван Петров", "uid": "123", "public_id": "abcdefghijklmnopqrstuvwxyz",
               "picture": "https://avatars.yandex.net/get-yapic/55/xy/islands-200", "links": ["https://vk.com/ivpetrov"],
               "url": "https://reviews.yandex.ru/user/abcdefghijklmnopqrstuvwxyz",
               "sources": [{"name": "Yandex Music", "url": "https://music.yandex.ru/users/ivan/playlists",
                            "status": "read"},
                           {"name": "Yandex Messenger", "url": "https://yandex.ru/chat", "status": "read"}]},
    "stats": {"found": 2, "completed": True},
}


def test_identifiers_are_the_found_addresses_and_the_profile_links_only():
    found = {(e.type, e.value) for e, _ in extract_entities(SAVED, "email_finder")}
    assert {("email", "ivan@yandex.ru"), ("email", "ivan@posteo.net"), ("url", "https://vk.com/ivpetrov")} <= found
    values = {v for _, v in found}
    assert not {"posteo.net", "runbox.com", "rambler.ru", "https://yandex.ru/chat"} & values
    assert not any("avatars.yandex.net" in v for v in values)


def test_cards_one_per_address_and_one_for_the_yandex_profile():
    cards = build_cards({"result_id": "r1", "service_name": "email_finder", "method_name": "find_emails",
                         "parameters": {"username": "ivan"}, "result": SAVED, "timestamp": "2026-12-05T10:00:00",
                         "children": []})
    accounts = {c["title"]: c for c in cards if c["kind"] == "account"}
    assert set(accounts) == {"Yandex", "Posteo"}
    yandex_cards = [c for c in cards if c["kind"] == "account" and c["title"] == "Yandex"]
    assert len(yandex_cards) == 2      # the mailbox, and the Yandex ID's profile
    profile = next(c for c in yandex_cards if c.get("url"))
    assert dict(map(tuple, profile["facts"]))["Public ID"] == "abcdefghijklmnopqrstuvwxyz"
    assert profile["picture"].startswith("https://avatars.yandex.net/")


def test_the_route_streams_and_saves(client, investigation, monkeypatch):
    monkeypatch.setattr(m, "check_mailboxes", fake_checks([m.MailboxResult("Posteo", "ivan@posteo.net", m.FOUND)]))
    response = client.get("/api/email-finder/stream", params={"username": "ivan", "investigation_id": investigation})
    assert response.headers["content-type"].startswith("text/event-stream")
    events = [json.loads(line[5:]) for line in response.text.splitlines() if line.startswith("data:")]
    assert [e["event_type"] for e in events] == ["saved_result", "started", "mailbox_result", "completed"]
    saved = [r for r in client.get(f"/api/investigations/{investigation}/results").json()["results"]
             if r["service_name"] == "email_finder"]
    assert len(saved) == 1 and saved[0]["method_name"] == "find_emails"
    status = client.get("/api/email-finder/status").json()
    assert status["yandex_session"] is False and {"yandex", "proton"} <= {p["id"] for p in status["providers"]}
    assert client.get("/email-finder").status_code == 200
