"""Username search's sites beyond WhatsMyName: Maigret's list (services/site_lists.py), the
self-test that decides which sites can be trusted (services/site_health.py), and the canary
that drops a hit on a site that says "found" for any name. No network: a local test site."""
import asyncio
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from services import site_health, site_lists
from services.username_service import CheckStatus, StreamingUsernameSearchService, canary_name

MAIGRET = {
    "engines": {"Discourse": {"site": {"checkType": "status_code", "url": "{urlMain}/u/{username}",
                                       "urlProbe": "{urlMain}/u/{username}.json"}}},
    "sites": {
        "Forum": {"engine": "Discourse", "urlMain": "https://forum.example.org", "usernameClaimed": "alice",
                  "alexaRank": 5000, "tags": ["forum"]},
        "Tiny": {"url": "https://tiny.example.net/{username}", "checkType": "message", "presenseStrs": ["Profile"],
                 "absenceStrs": ["No such user"], "usernameClaimed": "bob", "tags": ["coding"],
                 "regexCheck": "^[a-z]+$", "errors": {"Too many requests": "Rate limited"}},
        "GitHub": {"url": "https://github.com/{username}", "checkType": "status_code", "usernameClaimed": "x"},
        "Off": {"url": "https://off.example.com/{username}", "disabled": True},
        "Tor": {"url": "http://abc.onion/{username}", "protocol": "tor"},
        "ById": {"url": "https://ids.example.com/{username}", "type": "steam_id"},
        "Post": {"url": "https://post.example.com/{username}", "requestMethod": "POST"},
        "Fuzzy": {"url": "https://fuzzy.example.com/search?q={username}", "similarSearch": True},
        "Twin": {"url": "https://twin.example.io/{username}", "checkType": "response_url", "usernameClaimed": "t"},
    },
}


# ---------------------------------------------------------------------------
# Reading Maigret's list
# ---------------------------------------------------------------------------

def test_maigret_sites_are_converted_and_only_new_usable_ones_kept():
    sites = {s["name"]: s for s in site_lists.convert(MAIGRET, skip_domains={"github.com"}, taken_names={"Twin"})}
    assert set(sites) == {"Forum", "Tiny", "Twin (Maigret)"}      # GitHub is WhatsMyName's; the rest can't be used
    forum = sites["Forum"]
    assert forum["uri_check"] == "https://forum.example.org/u/{account}.json"   # the engine's probe
    assert forum["uri_pretty"] == "https://forum.example.org/u/{account}"
    assert forum["tier"] == "top" and forum["cat"] == "social" and forum["known"] == ["alice"]
    assert sites["Tiny"]["tier"] == "deep" and sites["Tiny"]["cat"] == "coding"
    assert sites["Twin (Maigret)"]["maigret"]["check"] == "response_url"
    assert site_lists.registrable("https://www.forum.example.co.uk/u/{account}") == "example.co.uk"


@pytest.mark.parametrize("status,text,redirected,expected", [
    (200, "<h1>Profile</h1>", False, "found"),
    (200, "No such user. Profile search", False, "not_found"),     # the absence text wins
    (200, "<h1>Welcome</h1>", False, "not_found"),                 # no presence text
    (404, "<h1>Nope</h1>", False, "not_found"),
    (200, "Too many requests", False, "error"),                    # the site's own error text
    (403, "Profile", False, "error"),
    (429, "Profile", False, "error"),
    (503, "Profile", False, "error"),
])
def test_maigret_message_checks(status, text, redirected, expected):
    [tiny] = [s for s in site_lists.convert(MAIGRET, set(), set()) if s["name"] == "Tiny"]
    assert site_lists.decide(tiny, status, text, redirected, "https://tiny.example.net/x")[0] == expected


def test_maigret_status_and_redirect_checks():
    sites = {s["name"]: s for s in site_lists.convert(MAIGRET, set(), set())}
    assert site_lists.decide(sites["Forum"], 200, '{"user": {"username": "alice"}}', False, "", "alice")[0] == "found"
    # found by the status code alone, the page must name the user: a busy or home page doesn't
    assert site_lists.decide(sites["Forum"], 200, "<h1>Too busy</h1>", False, "", "alice")[0] == "not_found"
    assert site_lists.decide(sites["Forum"], 404, "", False, "")[0] == "not_found"
    assert site_lists.decide(sites["Twin"], 200, "", True, "")[0] == "not_found"   # sent elsewhere
    assert site_lists.decide(sites["Twin"], 200, "", False, "")[0] == "found"
    # a message check with only absence texts: a 404 page that lacks them isn't a profile
    only_absence = {"maigret": {**sites["Tiny"]["maigret"], "presence": []}}
    assert site_lists.decide(only_absence, 404, "gone", False, "")[0] == "not_found"


def test_names_a_site_does_not_allow_are_not_asked():
    [tiny] = [s for s in site_lists.convert(MAIGRET, set(), set()) if s["name"] == "Tiny"]
    assert site_lists.username_fits(tiny, "bob") and not site_lists.username_fits(tiny, "bob_1")
    assert site_lists.username_fits({"regex": "(["}, "x")    # a broken pattern doesn't hide the site


# ---------------------------------------------------------------------------
# The self-test
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("known,known_status,fakes,expected", [
    ("alice", "found", [("not_found", ""), ("not_found", "")], site_health.OK),
    ("alice", "found", [("not_found", ""), ("found", "")], site_health.YES_TO_ANYTHING),
    ("alice", "not_found", [("not_found", ""), ("not_found", "")], site_health.MISSES),
    ("alice", "error", [("error", "Unexpected answer (HTTP 200): neither"), ("error", "Unexpected answer (HTTP 200)")],
     site_health.STALE),
    ("alice", "error", [("error", "Blocked by Cloudflare (HTTP 403)"), ("not_found", "")], site_health.BLOCKED),
    (None, None, [("not_found", ""), ("not_found", "")], site_health.MISSES),
])
def test_classify(known, known_status, fakes, expected):
    reason = fakes[0][1] if known_status == "error" else ""
    assert site_health.classify(known, known_status, fakes, reason)[0] == expected


def test_what_a_search_may_use(tmp_path):
    health = site_health.SiteHealth(tmp_path / "health.json")
    wmn, wmn_bad, wmn_fp = {"name": "A"}, {"name": "B"}, {"name": "C"}
    ok, untested, old = ({"name": n, "source": "maigret"} for n in ("M1", "M2", "M3"))
    health.record(wmn_bad, site_health.STALE)
    health.record(wmn_fp, site_health.YES_TO_ANYTHING)
    health.record(ok, site_health.OK)
    health.record(old, site_health.OK)
    health.data[site_health.key(old)]["checked"] -= (site_health.MAIGRET_TRUST_DAYS + 1) * 86400
    assert [health.usable(s) for s in (wmn, wmn_bad, wmn_fp, ok, untested, old)] == [
        True, False, False, True, False, False]   # WhatsMyName's unless shown bad; Maigret's only once passed
    health.save()
    assert site_health.SiteHealth(tmp_path / "health.json").usable(ok)
    # due: never tested, and passed ones after RETEST_DAYS, bad ones sooner
    later = time.time() + (site_health.RETRY_BAD_DAYS + 1) * 86400
    assert {s["name"] for s in health.due([wmn, wmn_bad, ok], now=later)} == {"A", "B"}
    # read the old way (an older HEALTH_VERSION): Maigret's is tested again and not used meanwhile
    health.data[site_health.key(ok)]["v"] = site_health.HEALTH_VERSION - 1
    assert not health.usable(ok) and health.due([ok]) == [ok]


def test_made_up_names_fit_the_site_and_look_different():
    names = site_health.made_up_names({"regex": "^[a-z]+$"})
    assert len(names) == 1 or all(n.isalpha() for n in names)
    names = site_health.made_up_names({})
    assert len(names) == 2 and names[0].isalpha() and "_" in names[1]


def test_canary_names_keep_the_shape():
    name = canary_name("Jo.hn_99")
    assert len(name) >= len("Jo.hn_99") and name[2] == "." and name[5] == "_" and name[6:8].isdigit()
    assert name[0].isupper() and name != "Jo.hn_99" and sum(c.isalpha() for c in name) >= 10


# ---------------------------------------------------------------------------
# Against a local site: the self-test, the canary, Deep search
# ---------------------------------------------------------------------------

class _Site(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        kind, user = self.path.strip("/").split("/", 1)
        user = user.removesuffix(".json")
        found = kind == "anyname" or user in ("alice", "someuser")
        body = (f"<h1>Profile {user}</h1>" if found else "No such user").encode()
        self.send_response(200 if found else 404)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture(scope="module")
def site():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Site)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


@pytest.fixture
def health(tmp_path, monkeypatch):
    fresh = site_health.SiteHealth(tmp_path / "health.json")
    monkeypatch.setattr(site_health, "health", fresh)
    return fresh


def _maigret_site(name, base, kind, tier="top"):
    return {"name": name, "source": "maigret", "cat": "social", "uri_check": f"{base}/{kind}/{{account}}",
            "uri_pretty": f"{base}/{kind}/{{account}}", "known": ["alice"], "tier": tier,
            "maigret": {"check": "status_code", "presence": [], "absence": [], "errors": {}, "ignore403": False,
                        "error_url": None}}


def test_the_self_test_against_a_site(site, health):
    service = StreamingUsernameSearchService(timeout_seconds=3, connect_timeout_seconds=1, stream_delay=0)
    good, liar = _maigret_site("Good", site, "real"), _maigret_site("Liar", site, "anyname")
    tested = asyncio.run(site_health.run_round(service, [good, liar]))
    assert tested == 2
    assert health.get(good)["status"] == site_health.OK
    assert health.get(liar)["status"] == site_health.YES_TO_ANYTHING
    assert health.usable(good) and not health.usable(liar)
    assert asyncio.run(site_health.run_round(service, [good, liar])) == 0   # nothing due again yet


def test_search_uses_tested_sites_and_the_canary_drops_any_name_hits(site, health):
    service = StreamingUsernameSearchService(timeout_seconds=3, connect_timeout_seconds=1, stream_delay=0)
    wmn_liar = {"name": "WmnLiar", "uri_check": f"{site}/anyname/{{account}}", "e_code": 200, "e_string": "Profile",
                "m_code": 404, "m_string": "No such user"}
    wmn_real = {**wmn_liar, "name": "WmnReal", "uri_check": f"{site}/real/{{account}}"}
    top, deep, untested = (_maigret_site("Top", site, "real"), _maigret_site("Deep", site, "real", "deep"),
                           _maigret_site("Untested", site, "real"))
    for s in (top, deep):
        health.record(s, site_health.OK)
    service.get_metadata = lambda: {"sites": [wmn_liar, wmn_real]}
    service.all_sites = lambda: [wmn_liar, wmn_real, top, deep, untested]

    async def run(**kw):
        return [e async for e in service.stream_search("someuser", **kw)]
    events = asyncio.run(run())
    results = {e.data["site_name"]: e.data for e in events if e.event_type.value == "site_result"}
    assert set(results) == {"WmnLiar", "WmnReal", "Top"}                 # Deep and Untested left out
    assert results["WmnReal"]["status"] == "found" and results["Top"]["status"] == "found"
    assert results["WmnLiar"]["status"] == CheckStatus.ERROR.value
    assert "any name" in results["WmnLiar"]["error_message"]
    assert health.get(wmn_liar)["status"] == site_health.YES_TO_ANYTHING  # learnt: left out next time
    started = events[0].data
    assert started["left_out"] == {"untested": 1, "deep": 1}

    events = asyncio.run(run(deep=True))
    names = {e.data["site_name"] for e in events if e.event_type.value == "site_result"}
    assert names == {"WmnReal", "Top", "Deep"}                            # the liar no longer asked
    assert events[0].data["left_out"] == {"false_positive": 1, "untested": 1}


def test_sites_status_endpoint(client, monkeypatch):
    from routes import username_routes
    monkeypatch.setattr(username_routes.search_service, "all_sites",
                        lambda: [{"name": "A"}, {"name": "M", "source": "maigret", "tier": "deep"}])
    data = client.get("/api/username/sites").json()
    assert data["counts"] == {"wmn": 1, "maigret_deep_untested": 1}
    assert data["maigret"] is False and data["self_test"]["enabled"] is False   # off in the tests' settings


def test_a_site_that_timed_out_is_tested_again_given_longer(health, monkeypatch):
    calls = []

    async def fake_test(tester, client, site):
        calls.append((site["name"], tester.timeout_seconds))
        if site["name"] == "Slow" and len(calls) <= 2:
            return site_health.BLOCKED, "Timeout"
        return site_health.OK, ""
    monkeypatch.setattr(site_health, "test_site", fake_test)
    service = StreamingUsernameSearchService(timeout_seconds=10, connect_timeout_seconds=5, stream_delay=0)
    slow, quick = {"name": "Slow", "uri_check": "https://slow.test/{account}"}, \
        {"name": "Quick", "uri_check": "https://quick.test/{account}"}
    monkeypatch.setattr("utils.browser_client.resolve_host", lambda host: asyncio.sleep(0))
    asyncio.run(site_health.run_round(service, [slow, quick]))
    assert health.get(slow)["status"] == site_health.OK and health.get(quick)["status"] == site_health.OK
    assert ("Slow", site_health.RETRY_TIMEOUT) in calls and len(calls) == 3   # one more try, given longer
