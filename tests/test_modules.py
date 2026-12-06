"""Modules without tests of their own: GHunt (through a stand-in script), OSINT Industries,
IP, NS, web dorking, face search, the case report. Every outside service is mocked."""
import asyncio
import json
import sys
import time
from uuid import UUID

import httpx
import pytest
from fastapi import HTTPException


def _mock_client(monkeypatch, module, answer):
    real = httpx.AsyncClient
    monkeypatch.setattr(module.httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(answer),
                                          **{k: v for k, v in kw.items() if k != "proxy"}))


# ---- GHunt ----

STAND_IN = """
import json, sys
args = sys.argv[1:]
out = args[args.index("--json") + 1]
target = args[1] if args[0] != "spiderdal" else args[2]
if target.startswith("nobody"):
    print("[-] The account wasn't found."); sys.exit(1)
if target.startswith("nologin"):
    print("[-] No credentials found, please run login"); sys.exit(1)
json.dump({"module": args[0], "target": target, "PROFILE_CONTAINER": {}}, open(out, "w", encoding="utf-8"))
"""


@pytest.fixture
def ghunt(tmp_path, monkeypatch):
    from services import ghunt_service
    script = tmp_path / "main.py"
    script.write_text(STAND_IN, encoding="utf-8")
    settings = {"GHUNT_VENV_PATH": sys.executable, "GHUNT_SCRIPT_PATH": str(script)}
    monkeypatch.setattr(ghunt_service, "get_setting", lambda key, default=None: settings.get(key, default))
    service = ghunt_service.GHuntService()
    service.work_dir = tmp_path
    return ghunt_service, service


def test_ghunt_runs_and_cleans_up(ghunt):
    module, service = ghunt
    result = asyncio.run(service.run("email", "someone@gmail.com"))
    assert result["module"] == "email" and result["target"] == "someone@gmail.com"
    assert not list(service.work_dir.glob("email_*.json"))   # the output file is removed


def test_ghunt_says_not_found_and_not_logged_in(ghunt):
    module, service = ghunt
    with pytest.raises(module.GHuntNotFound):
        asyncio.run(service.run("email", "nobody@gmail.com"))
    with pytest.raises(module.GHuntError, match="not logged in"):
        asyncio.run(service.run("email", "nologin@gmail.com"))


@pytest.mark.parametrize("kind,target", [("email", "-x@gmail.com"), ("gaia", "123"), ("geolocate", "zz"),
                                         ("email", "not an email"), ("spiderdal", "bad domain")])
def test_ghunt_refuses_odd_targets(ghunt, kind, target):
    module, service = ghunt
    with pytest.raises(module.GHuntError):
        service.validate(kind, target)


# ---- OSINT Industries ----

def test_oi_rejected_key_is_not_a_login_error(monkeypatch):
    from services import oi_service
    monkeypatch.setattr(oi_service, "get_setting", lambda key, default=None: "OI-KEY")
    _mock_client(monkeypatch, oi_service, lambda r: httpx.Response(401, json={"error": "bad key"}))
    response = asyncio.run(oi_service.OiService().query_oi_api("email", "a@b.test"))
    assert response.status_code == 502 and b"rejected the API key" in response.body


def test_oi_pdf_goes_with_the_case(client, investigation, monkeypatch):
    from services import oi_service
    monkeypatch.setattr(oi_service, "get_setting", lambda key, default=None: "OI-KEY")
    _mock_client(monkeypatch, oi_service, lambda r: httpx.Response(
        200, content=b"%PDF-1.4 report", headers={"content-type": "application/pdf"}))
    answer = client.get("/api/oi/query", params={"type": "email", "query": "a@b.test", "format": "pdf"},
                        headers={"X-Investigation-ID": investigation})
    url = answer.json()["url"]
    assert url.startswith(f"/api/investigations/{investigation}/files/")
    assert client.get(url).content == b"%PDF-1.4 report"


def test_oi_background_jobs_use_the_stream():
    from services.module_registry import MODULES_BY_ID
    spec = MODULES_BY_ID["oi"].accepts["email"]
    assert spec.path == "/api/oi/stream" and spec.stream
    assert spec.build("a@b.test") == {"params": {"type": "email", "query": "a@b.test"}}


def test_oi_cards_from_a_module():
    from services.oi_service import normalize_oi
    cards = normalize_oi([{"module": "github", "status": "found", "spec_format": [
        {"registered": {"value": True}, "username": {"value": "jdoe"}, "profile_url": {"value": "https://github.com/jdoe"}}],
        "front_schemas": [{"image": "https://avatars.test/jdoe.png"}]}])
    assert len(cards) == 1


# ---- IP ----

def test_ip_without_a_shodan_key_uses_internetdb(monkeypatch):
    from services import ip_service
    monkeypatch.setattr(ip_service, "get_setting", lambda key, default=None: None)
    monkeypatch.setattr(ip_service.IPService, "_reverse_dns", staticmethod(lambda ip: asyncio.sleep(0)))

    def answer(request):
        if request.url.host == "internetdb.shodan.io":
            return httpx.Response(200, json={"ports": [22, 443], "hostnames": ["host.example.test"], "cpes": [],
                                             "vulns": ["CVE-2024-0001"], "tags": ["cloud"], "ip": "8.8.8.8"})
        return httpx.Response(200, json={"ip": "8.8.8.8", "org": "AS15169 Google LLC"})

    _mock_client(monkeypatch, ip_service, answer)
    result = asyncio.run(ip_service.IPService().lookup_ip("8.8.8.8"))
    shodan = result["shodan_info"]
    assert shodan["source"] == "InternetDB" and shodan["ports"] == [22, 443] and shodan["vulns"] == ["CVE-2024-0001"]


def test_ip_refuses_private_addresses():
    from services.ip_service import IPService
    result = asyncio.run(IPService().lookup_ip("192.168.1.10"))
    assert result["warnings"] and "basic_info" not in result


# ---- NS (HackerTarget) ----

def test_ns_reads_the_list_and_its_errors(monkeypatch):
    from services import ns_service
    answers = {"ns1.test": "a.test\nb.test\nc.test\n", "ns2.test": "b.test\nc.test\nd.test\n"}
    monkeypatch.setattr(ns_service, "proxied_get",
                        lambda url, params=None, **kw: httpx.Response(200, text=answers[params["q"]],
                                                                      request=httpx.Request("GET", url)))
    monkeypatch.setattr(ns_service, "get_setting", lambda key, default=None: None)
    assert ns_service.NsService().get_shared_domains("ns1.test", "ns2.test") == ["b.test", "c.test"]
    answers["ns1.test"] = "API count exceeded - Increase Quota with Membership"
    with pytest.raises(ns_service.NsLookupError, match="API count exceeded"):
        ns_service.NsService().get_domains_api("ns1.test")


# ---- web dorking ----

def test_a_failed_dork_says_why_without_the_key(monkeypatch):
    from services import web_search_service as ws
    _mock_client(monkeypatch, ws, lambda r: httpx.Response(429, json={"error": "Your account has run out of searches."}))
    executor = ws.SearchExecutor("SERP-SECRET")
    real_sleep = asyncio.sleep
    monkeypatch.setattr(ws.asyncio, "sleep", lambda seconds: real_sleep(0))
    [result] = asyncio.run(executor.search_multiple(["\"jdoe\""], ws.SearchEngine.GOOGLE))
    assert result["error"] == "SerpAPI: Your account has run out of searches."
    assert "SERP-SECRET" not in json.dumps(result)


# ---- face search ----

def test_face_search_errors_hide_the_service_url(monkeypatch):
    from services import face_search_service as fs
    from fastapi import UploadFile
    import io
    real = httpx.AsyncClient
    monkeypatch.setattr(fs, "make_async_client", lambda **kw: real(
        transport=httpx.MockTransport(lambda r: httpx.Response(503)), **kw))
    upload = UploadFile(file=io.BytesIO(b"\xff\xd8 not really a jpeg"), filename="face.jpg")
    with pytest.raises(HTTPException) as raised:
        asyncio.run(fs.FaceSearch().search(upload))
    assert raised.value.detail == "Face search failed: the service answered HTTP 503"


# ---- case report ----

def test_case_report_lists_marked_identifiers_once(client, investigation):
    from routes.investigation_routes import investigation_service as service
    inv = UUID(investigation)
    service.save_investigation_result(inv, "whois", "lookup", {"domain": "site.test"},
                                      {"email": "owner.name@gmail.com", "registrar": "Reg"})
    key = next(e["key"] for e in service.get_entities(inv) if e["type"] == "email")
    service.set_entity_triage(inv, key, "confirmed", None)
    page = client.get(f"/api/investigations/{investigation}/report").text
    assert page.count("owner.name@gmail.com") >= 1


def test_telegram_readiness_never_waits_on_a_stale_check(monkeypatch):
    from services import module_registry as registry
    monkeypatch.setattr(registry, "_telegram_cache", {"at": 0.0, "ok": None, "task": None})
    calls = []

    async def scenario():
        gate = asyncio.Event()
        answers = [True, False]

        async def check():
            calls.append(1)
            if len(calls) > 1:
                await gate.wait()   # Telegram answering slowly
            ok = answers[len(calls) - 1]
            registry._telegram_cache.update(at=time.monotonic(), ok=ok)
            return ok

        monkeypatch.setattr(registry, "_check_telegram", check)
        assert await registry.telegram_authorized() is True   # the first check is waited for
        assert len(calls) == 1
        registry._telegram_cache["at"] = time.monotonic() - registry.TELEGRAM_CHECK_EVERY - 1
        started = time.monotonic()
        assert await registry.telegram_authorized() is True   # the last answer, at once
        assert await registry.telegram_authorized() is True
        assert time.monotonic() - started < 0.5
        await asyncio.sleep(0)
        assert len(calls) == 2   # one check in the background, not one per caller
        gate.set()
        await registry._telegram_cache["task"]
        assert await registry.telegram_authorized() is False

    asyncio.run(scenario())
