"""OathNet (mocked: every real search takes one of the plan's daily lookups). The answers
are shaped like the API's (docs.oathnet.org, and a real breach answer's fields)."""
import asyncio
import json

import httpx
import pytest

from services import oathnet_service
from services.entities import entities_from_parameters, extract_entities
from services.investigations.cards import build_cards
from services.oathnet_service import OathNetError, detect_kind

LOOKUPS = {"used_today": 3, "left_today": 97, "daily_limit": 100, "is_unlimited": False}


def _envelope(data, locked=0):
    return {"success": True, "message": "Request completed successfully", "data": data,
            "_meta": {"lookups": LOOKUPS, "result_access": {"availability": "complete",
                                                            "locked_preview_count": locked}}}


BREACHES = _envelope({
    "items": [
        {"id": "a1", "dbname": "moneyveo.ua", "email": "jdoe@corp.test", "email_domain": "corp.test",
         "full_name": "John Doe", "phone_number": "+380671234567", "date_birth": "1990-05-01", "age": 35,
         "country": "UA", "indexed_at": "2026-01-01T00:00:00Z", "_version_": 18455, "city": ""},
        {"id": "a2", "dbname": "1win.com", "email": "jdoe@corp.test", "username": "jdoe_ua",
         "password": "Hunter2!", "ip": "81.2.69.160"},
    ],
    "meta": {"total": 2, "total_relation": "eq", "count": 2, "has_more": False, "total_pages": 1},
    "dbname_info": {"moneyveo.ua": {"Title": "Moneyveo", "Domain": "moneyveo.ua", "PwnCount": 1200000,
                                    "Description": "<p>Loans</p>"},
                    "1win.com": {"Title": "1win", "Domain": "1win.com", "BreachDate": "2024-11-30",
                                 "PwnCount": 96000}},
    "next_cursor": None,
}, locked=3)

CREDENTIALS = _envelope({
    "items": [
        {"id": "c1", "log_id": "vic_001", "url_str": "https://accounts.google.com/signin",
         "domain": ["google.com"], "subdomain": ["accounts.google.com"], "path": ["/signin"],
         "username": "jdoe@corp.test", "password": "Hunter2!", "email": ["jdoe@corp.test"],
         "log": "https://accounts.google.com/signin:jdoe@corp.test:Hunter2!", "pwned_at": "2024-03-15T10:30:00Z"},
        {"id": "c2", "log_id": "vic_002", "url": "https://forum.example/login", "domain": ["forum.example"],
         "log": "https://forum.example/login:jdoe_gamer:qwerty",
         "username": "jdoe_gamer", "password": "qwerty", "pwned_at": "2023-01-02T00:00:00Z"},
    ],
    "meta": {"count": 2, "total": 156, "has_more": True},
    "next_cursor": "CURSOR-2",
})

# the docs' guide names (device_user_str...), not the spec's: both are read
VICTIMS = _envelope({
    "items": [{"log_id": "vic_001", "device_user_str": ["Johnny"], "hwids_str": ["HW-1"],
               "device_ips": ["93.184.216.34"], "device_emails_str": ["johnny.home@mail.test"],
               "discord_ids": ["396488966779392318"], "total_docs": 54, "device_os": "Windows 10",
               "device_country": "UA", "domains": ["google.com", "steamcommunity.com"],
               "pwned_at": "2024-03-15T10:30:00Z"}],
    "meta": {"count": 1, "total": 1, "has_more": False},
    "next_cursor": None,
})

HOLEHE = _envelope({"domains": ["spotify.com", "en.gravatar.com"]})


@pytest.fixture
def oathnet(monkeypatch):
    """A stand-in OathNet; ``state["answers"]`` maps a path to (status, body)."""
    state = {"requests": [], "answers": {
        "/api/service/search/init": (200, _envelope({"session": {"id": "sess_1"},
                                                     "user": {"daily_lookups": {"used": 2, "remaining": 98,
                                                                                "limit": 100}}})),
        "/api/service/v2/breach/search": (200, BREACHES),
        "/api/service/v2/stealer/search": (200, CREDENTIALS),
        "/api/service/v2/victims/search": (200, VICTIMS),
        "/api/service/holehe": (200, HOLEHE),
    }}

    def answer(request: httpx.Request) -> httpx.Response:
        state["requests"].append(request)
        status, body = state["answers"].get(request.url.path, (404, {"success": False, "message": "Not found"}))
        if isinstance(body, bytes):
            return httpx.Response(status, content=body)
        if isinstance(body, str):
            return httpx.Response(status, text=body)
        return httpx.Response(status, json=body)

    monkeypatch.setattr(oathnet_service, "_client",
                        lambda timeout: httpx.AsyncClient(transport=httpx.MockTransport(answer), timeout=timeout))
    keys = {"OATHNET_API_KEY": "OATH-SECRET"}
    monkeypatch.setattr(oathnet_service, "get_setting", lambda key, default=None: keys.get(key, default))
    state["keys"] = keys
    return state


def _asked(state, path):
    return [r for r in state["requests"] if r.url.path == path]


def test_kinds_are_read_from_what_is_typed():
    assert detect_kind("jdoe@corp.test") == "email"
    assert detect_kind("76561199443618616") == "steam_id"
    assert detect_kind("300760994454437890") == "discord_id"
    assert detect_kind("81.2.69.160") == "ip"
    assert detect_kind("+380 67 123 45 67") == "phone"
    assert detect_kind("corp.test") == "domain"
    assert detect_kind("John Doe") == "name"
    assert detect_kind("jdoe_ua") == "username"


def test_a_search_is_one_session_with_every_section_and_the_email_lookups(oathnet):
    result = asyncio.run(oathnet_service.lookup("jdoe@corp.test", "email"))
    [init] = _asked(oathnet, "/api/service/search/init")
    assert json.loads(init.content) == {"query": "jdoe@corp.test", "search_type": "email"}
    for path in ("/api/service/v2/breach/search", "/api/service/v2/stealer/search", "/api/service/v2/victims/search",
                 "/api/service/holehe"):
        [request] = _asked(oathnet, path)
        assert request.url.params["search_id"] == "sess_1"
    assert _asked(oathnet, "/api/service/v2/breach/search")[0].url.params["q"] == "jdoe@corp.test"
    # computers by the field holding the email, not "q" (which matches each word anywhere)
    victims = _asked(oathnet, "/api/service/v2/victims/search")[0].url.params
    assert victims.get_list("email[]") == ["jdoe@corp.test"] and "q" not in victims
    assert not _asked(oathnet, "/api/service/ghunt")     # not a Gmail address
    assert all(r.headers["x-api-key"] == "OATH-SECRET" for r in oathnet["requests"])
    assert all("OATH-SECRET" not in str(r.url) for r in oathnet["requests"])   # never in a URL

    breaches = result["breaches"]
    assert breaches["total"] == 2 and breaches["databases"]["1win.com"] == {
        "title": "1win", "domain": "1win.com", "date": "2024-11-30", "records": 96000}
    first = breaches["items"][0]
    assert "_version_" not in first and "city" not in first and first["full_name"] == "John Doe"
    credentials = result["credentials"]
    assert credentials["total"] == 156 and credentials["next_cursor"] == "CURSOR-2"
    assert "log" not in credentials["items"][0] and "log" not in credentials["items"][1]   # url:login:password again
    victim = result["victims"]["items"][0]
    assert victim["device_users"] == ["Johnny"] and victim["device_emails"] == ["johnny.home@mail.test"]
    assert result["extras"] == {"holehe": {"domains": ["en.gravatar.com", "spotify.com"]}}
    assert result["search_id"] == "sess_1" and result["locked"] == 3
    assert result["lookups"]["left_today"] == 97 and oathnet_service.last_lookups["left_today"] == 97
    assert "problems" not in result


def test_a_gmail_address_also_asks_ghunt_and_a_username_the_game_sites(oathnet):
    oathnet["answers"]["/api/service/ghunt"] = (200, _envelope({"status": "ok", "data": {"profile": {
        "Name": "John Doe", "Gaia ID": "112233445566778899001", "Profile Picture": "https://lh3.example/p.jpg"}}}))
    result = asyncio.run(oathnet_service.lookup("jdoe@gmail.com", "email"))
    assert result["extras"]["ghunt"] == {"name": "John Doe", "gaia_id": "112233445566778899001",
                                         "picture": "https://lh3.example/p.jpg"}

    oathnet["requests"].clear()
    oathnet["answers"]["/api/service/roblox-userinfo"] = (200, _envelope({
        "username": "jdoe", "Current Username": "jdoe", "Old Usernames": "jd_old, jdoe2", "Display Name": "JD",
        "user_id": "65", "Discord": "", "Join Date": "2016-02-27T21:06:40.3Z"}))
    oathnet["answers"]["/api/service/mc-history"] = (503, {"success": False, "message": "Upstream unavailable"})
    result = asyncio.run(oathnet_service.lookup("jdoe", "username"))
    assert result["extras"]["roblox"] == {"id": "65", "username": "jdoe", "display_name": "JD",
                                          "joined": "2016-02-27T21:06:40.3Z", "old_usernames": ["jd_old", "jdoe2"]}
    assert result["not_found"] == ["xbox", "steam"]     # 404s: no account there
    assert result["problems"] == ["Minecraft: unavailable at OathNet right now, try again later "
                                  "(HTTP 503: Upstream unavailable)"]
    assert {r.url.path for r in oathnet["requests"]} >= {"/api/service/roblox-userinfo", "/api/service/xbox"}

    oathnet["requests"].clear()
    asyncio.run(oathnet_service.lookup("jdoe", "username", extras=False))
    assert not _asked(oathnet, "/api/service/roblox-userinfo")


def test_a_name_is_searched_in_breaches_only(oathnet):
    # stealer logs and infected computers have no name field: a name in "q" matched
    # thousands of unrelated logs by its words
    result = asyncio.run(oathnet_service.lookup("John Michael Doe", "name"))
    assert _asked(oathnet, "/api/service/v2/breach/search")[0].url.params["q"] == "John Michael Doe"
    assert not _asked(oathnet, "/api/service/v2/stealer/search")
    assert not _asked(oathnet, "/api/service/v2/victims/search")
    assert result["not_searched"] == ["credentials", "victims"] and "credentials" not in result

    oathnet["requests"].clear()
    asyncio.run(oathnet_service.lookup("jdoe", "username", extras=False))
    assert _asked(oathnet, "/api/service/v2/victims/search")[0].url.params.get_list("username[]") == ["jdoe"]
    assert _asked(oathnet, "/api/service/v2/stealer/search")[0].url.params["q"] == "jdoe"

    oathnet["requests"].clear()
    asyncio.run(oathnet_service.more("victims", "jdoe", "CUR", "sess_1", "username"))
    assert _asked(oathnet, "/api/service/v2/victims/search")[0].url.params.get_list("username[]") == ["jdoe"]


def test_a_refused_section_is_said_and_the_rest_kept_a_bad_key_stops_the_search(oathnet):
    oathnet["answers"]["/api/service/v2/victims/search"] = (403, {"success": False,
                                                                  "message": "Upgrade required"})
    oathnet["answers"]["/api/service/v2/stealer/search"] = (200, _envelope({"items": [], "meta": {"total": 0}}))
    result = asyncio.run(oathnet_service.lookup("jdoe@corp.test", "email"))
    assert result["problems"] == ["Infected computers: Not on this OathNet plan (Upgrade required)"]
    assert result["credentials"] == {"items": [], "total": 0} and len(result["breaches"]["items"]) == 2

    oathnet["answers"]["/api/service/v2/breach/search"] = (401, {"success": False, "message": "Invalid API key."})
    with pytest.raises(OathNetError) as e:
        asyncio.run(oathnet_service.lookup("jdoe@corp.test", "email"))
    assert e.value.status_code == 502 and "API key" in str(e.value)     # never a 401 (that's our login)

    oathnet["keys"].clear()
    with pytest.raises(OathNetError, match="Add the OathNet API key"):
        asyncio.run(oathnet_service.lookup("jdoe@corp.test", "email"))


def test_without_a_session_each_call_goes_alone(oathnet):
    oathnet["answers"]["/api/service/search/init"] = (500, "oops")
    result = asyncio.run(oathnet_service.lookup("jdoe@corp.test", "email", extras=False))
    assert "search_id" not in result
    assert "search_id" not in _asked(oathnet, "/api/service/v2/breach/search")[0].url.params


def test_the_next_page_of_a_section(oathnet):
    page = asyncio.run(oathnet_service.more("credentials", "jdoe@corp.test", "CURSOR-2", "sess_1", "email"))
    [request] = _asked(oathnet, "/api/service/v2/stealer/search")
    assert request.url.params["cursor"] == "CURSOR-2" and request.url.params["search_id"] == "sess_1"
    assert set(page) == {"query", "type", "credentials", "page", "search_id", "lookups"}

    oathnet["answers"]["/api/service/v2/stealer/search"] = (400, {"success": False,
                                                                  "message": "Cursor expired or invalid"})
    with pytest.raises(OathNetError) as e:
        asyncio.run(oathnet_service.more("credentials", "jdoe@corp.test", "OLD", "sess_1"))
    assert e.value.status_code == 410


PNG = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + bytes(200)
FILES = "/api/service/v2/victims/vic_001/files/"


def _log_files(oathnet):
    oathnet["answers"]["/api/service/v2/victims/vic_001"] = (200, {
        "log_id": "vic_001", "log_name": "Johnny",
        "victim_tree": {"id": "root", "name": "StealerLog", "type": "directory",
                        "children": [{"id": "f1", "name": "passwords.txt", "type": "file", "size_bytes": 12}]}})
    oathnet["answers"][FILES + "f1"] = (200, "site: a\nlogin: b\n")
    oathnet["answers"][FILES + "shot"] = (200, PNG)
    oathnet["answers"][FILES + "wallet"] = (200, b"SQLite format 3\x00" + bytes(range(256)) * 40)
    # named like a picture, but a page: shown as text, never as an image or a page
    oathnet["answers"][FILES + "fake"] = (200, "<html><script>alert(1)</script></html>")
    oathnet["answers"]["/api/service/v2/victims/vic_001/archive"] = (200, b"PK\x03\x04zip")


def test_a_logs_files_are_shown_by_what_they_are_and_ids_cannot_reach_another_path(oathnet):
    _log_files(oathnet)
    files = asyncio.run(oathnet_service.victim_files("vic_001", "sess_1"))
    assert files["tree"]["children"][0]["name"] == "passwords.txt"
    assert asyncio.run(oathnet_service.victim_file("vic_001", "f1")) == ("text", b"site: a\nlogin: b\n", False)
    assert asyncio.run(oathnet_service.victim_file("vic_001", "shot")) == ("image/png", PNG, False)
    assert asyncio.run(oathnet_service.victim_file("vic_001", "wallet")) == ("binary", b"", False)
    assert asyncio.run(oathnet_service.victim_file("vic_001", "fake"))[0] == "text"
    assert oathnet_service.as_text("Привіт".encode("utf-16")) == "Привіт"
    for bad in ("../x", "a/b", ""):
        with pytest.raises(OathNetError):
            asyncio.run(oathnet_service.victim_file("vic_001", bad))


def test_files_and_the_whole_log_download(oathnet, client):
    _log_files(oathnet)
    shot = client.get("/api/oathnet/victims/vic_001/files/shot", params={"search_id": "sess_1"})
    assert shot.headers["content-type"] == "image/png" and shot.content == PNG
    assert "sandbox" in shot.headers["content-security-policy"] and shot.headers["x-content-type-options"] == "nosniff"
    wallet = client.get("/api/oathnet/victims/vic_001/files/wallet")
    assert wallet.json() == {"binary": True}
    fake = client.get("/api/oathnet/victims/vic_001/files/fake")
    assert fake.headers["content-type"].startswith("text/plain")
    saved = client.get("/api/oathnet/victims/vic_001/files/wallet",
                       params={"download": "true", "name": 'Wallets\\Exodus/"seed"\r\n файл.dat'})
    assert saved.content.startswith(b"SQLite format 3")
    disposition = saved.headers["content-disposition"]
    assert disposition.startswith('attachment; filename="seed') and "\r" not in disposition and "/" not in disposition
    assert "filename*=UTF-8''seed%20%D1%84%D0%B0%D0%B9%D0%BB.dat" in disposition
    assert saved.headers["content-type"] == "application/octet-stream"
    archive = client.get("/api/oathnet/victims/vic_001/archive", params={"search_id": "sess_1"})
    assert archive.content == b"PK\x03\x04zip" and archive.headers["content-type"] == "application/zip"
    assert 'filename="oathnet-log-vic_001.zip"' in archive.headers["content-disposition"]
    assert _asked(oathnet, "/api/service/v2/victims/vic_001/archive")[0].url.params["search_id"] == "sess_1"
    oathnet["answers"]["/api/service/v2/victims/vic_001/archive"] = (403, {"success": False,
                                                                          "message": "Upgrade required"})
    refused = client.get("/api/oathnet/victims/vic_001/archive")
    assert refused.status_code == 502 and "Upgrade required" in refused.json()["detail"]


def _saved():
    return asyncio.run(oathnet_service.lookup("jdoe@corp.test", "email"))


def test_identifiers_are_the_persons_not_the_sites_or_passwords(oathnet):
    result = _saved()
    keys = {e.key for e, _ in extract_entities(result, "oathnet")}
    assert {"email:jdoe@corp.test", "username:jdoe_ua", "username:jdoe_gamer", "ip:81.2.69.160",
            "ip:93.184.216.34", "email:johnny.home@mail.test", "phone:+380671234567", "name:John Doe"} <= keys
    # only the emails' own domains: not the breached sites or the sites logins were stolen for
    assert {k for k in keys if k.startswith("domain:")} == {"domain:corp.test", "domain:mail.test"}
    assert not {k for k in keys if k.startswith("url:")}
    assert [e.key for e in entities_from_parameters({"query": "jdoe@corp.test", "kind": "email"}, "oathnet")] == [
        "email:jdoe@corp.test"]
    assert entities_from_parameters({"query": "300760994454437890", "kind": "discord_id"}, "oathnet") == []


def test_cards_a_card_per_breach_an_infected_computer_with_its_logins_and_the_accounts(oathnet):
    record = {"result_id": "r1", "service_name": "oathnet", "method_name": "search",
              "parameters": {"query": "jdoe@corp.test", "kind": "email"}, "result": _saved(),
              "timestamp": "2026-01-01T10:00:00", "children": []}
    cards = build_cards(record)
    by_key = {c["key"]: c for c in cards}
    win = by_key["breach:1win:email:jdoe@corp.test"]
    assert win["title"] == "1win" and win["date"] == "2024-11-30" and "password" in win["flags"]
    assert ["password", win["traits"][0][1], "H••••••!"] in win["traits"]
    assert by_key["breach:moneyveo:email:jdoe@corp.test"]["subtitle"] == "John Doe"
    computer = by_key["breach:infostealer:oathnet:vic_001"]
    assert computer["title"] == "Infected computer" and computer["date"] == "2024-03-15"
    assert "ip:93.184.216.34" in computer["exposed"]
    assert ["Login", "accounts.google.com · jdoe@corp.test"] in computer["facts"]
    # the same password in a breach and a stealer log: the cards share it
    assert {t[1] for t in computer["traits"] if t[0] == "password"} & {t[1] for t in win["traits"]}
    lone = by_key["breach:infostealer:oathnet:vic_002"]
    assert lone["title"] == "Stealer log" and "username:jdoe_gamer" in lone["exposed"]
    assert by_key["account:spotify:email:jdoe@corp.test"]["kind"] == "account"


def test_the_route_saves_the_search_and_its_next_page_under_it(oathnet, client, investigation):
    response = client.get("/api/oathnet/search", params={"query": "jdoe@corp.test", "kind": "email",
                                                          "investigation_id": investigation})
    assert response.status_code == 200, response.text
    result_id = response.headers["X-Investigation-Result-ID"]
    more = client.get("/api/oathnet/more", params={"section": "credentials", "query": "jdoe@corp.test",
                                                   "cursor": "CURSOR-2", "search_id": "sess_1", "kind": "email",
                                                   "investigation_id": investigation},
                      headers={"X-Parent-Result-ID": result_id})
    assert more.status_code == 200, more.text
    saved = client.get(f"/api/investigations/{investigation}/results/{result_id}").json()["result"]
    assert saved["service_name"] == "oathnet" and saved["result"]["search_id"] == "sess_1"
    assert [c["method_name"] for c in saved["children"]] == ["more"]

    oathnet["answers"]["/api/service/v2/breach/search"] = (401, {"success": False, "message": "Invalid API key."})
    refused = client.get("/api/oathnet/search", params={"query": "jdoe@corp.test", "kind": "email"})
    assert refused.status_code == 502 and "API key" in refused.json()["detail"]
    assert client.get("/api/oathnet/victims/vic_001/files/..%2Fx").status_code in (404, 422)
