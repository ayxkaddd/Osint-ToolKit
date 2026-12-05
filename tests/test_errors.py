"""Errors tell the browser what went wrong, never the request URL (with its API key) or paths."""
import httpx
import pytest
from fastapi import HTTPException

from utils.errors import describe, fail

KEYED_URL = "https://api.example.test/search?api_key=SECRET-KEY-123&q=x"


def _status_error(code=401):
    request = httpx.Request("GET", KEYED_URL)
    return httpx.HTTPStatusError("boom " + KEYED_URL, request=request, response=httpx.Response(code, request=request))


def test_describe_leaves_out_urls_and_keys():
    assert describe(_status_error(401)) == "the service answered HTTP 401"
    assert describe(httpx.ConnectError("x " + KEYED_URL, request=httpx.Request("GET", KEYED_URL))) == \
        "could not reach api.example.test"
    assert describe(httpx.ReadTimeout("slow")) == "no answer in time"
    assert "SECRET" not in describe(OSError(f"cannot open /srv/{KEYED_URL}"))


def test_fail_keeps_messages_meant_for_the_user():
    meant = HTTPException(status_code=401, detail="Add the API key in Settings")
    with pytest.raises(HTTPException) as raised:
        fail("Lookup failed", meant)
    assert raised.value is meant


def test_fail_logs_the_details(caplog):
    try:
        raise _status_error(403)
    except httpx.HTTPStatusError as e:
        with pytest.raises(HTTPException) as raised:
            fail("Lookup failed", e, 502)
    assert raised.value.status_code == 502
    assert raised.value.detail == "Lookup failed: the service answered HTTP 403"
    assert "SECRET-KEY-123" in caplog.text  # the whole error is in the server log


def test_a_failing_lookup_does_not_show_the_key(client, monkeypatch):
    from routes import whois_routes

    async def broken(domain):
        raise _status_error(401)

    monkeypatch.setattr(whois_routes.whois_service, "lookup_whois", broken)
    response = client.get("/api/domain/whois", params={"domain": "example.test"})
    assert response.status_code == 500
    assert "SECRET" not in response.text and "api.example.test" not in response.text
    assert response.json()["detail"] == "WHOIS lookup failed: the service answered HTTP 401"


def test_request_urls_are_not_logged(app):
    import logging
    # httpx logs each request's URL, query string and its key included, at INFO
    assert logging.getLogger("httpx").getEffectiveLevel() > logging.INFO
    assert logging.getLogger("httpcore").getEffectiveLevel() > logging.INFO


def test_ip_lookup_errors_do_not_carry_keys(monkeypatch):
    import asyncio
    from services import ip_service

    seen = []

    def answer(request):
        seen.append(request)
        return httpx.Response(403, request=request)

    real_client = httpx.AsyncClient
    monkeypatch.setattr(ip_service.httpx, "AsyncClient",
                        lambda **kw: real_client(transport=httpx.MockTransport(answer), **kw))
    keys = {"SHODAN_API_KEY": "SHODAN-SECRET", "IPINFO_API_TOKEN": "IPINFO-SECRET",
            "ABUSEIPDB_API_KEY": "ABUSE-SECRET"}
    monkeypatch.setattr(ip_service, "get_setting", lambda key, default=None: keys.get(key, default))
    monkeypatch.setattr(ip_service.IPService, "_reverse_dns", staticmethod(lambda ip: asyncio.sleep(0)))

    result = asyncio.run(ip_service.IPService().lookup_ip("8.8.8.8"))
    assert "SECRET" not in str(result)
    assert result["basic_info"]["error"] == "the service answered HTTP 403"
    ipinfo = next(r for r in seen if r.url.host == "ipinfo.io")
    assert "token" not in str(ipinfo.url) and ipinfo.headers["authorization"] == "Bearer IPINFO-SECRET"


def test_checking_the_whoisxml_key_spends_nothing(monkeypatch):
    from routes import setup_routes
    calls = []

    def fake_get(url, params=None, **kw):
        calls.append((url, params))
        raise httpx.ConnectError("down " + url + "?apiKey=" + params["apiKey"], request=httpx.Request("GET", url))

    monkeypatch.setattr(setup_routes.httpx, "get", fake_get)
    answer = setup_routes.validate_whois_history_api("WX-SECRET")
    assert calls[0][1]["mode"] == "preview"   # "purchase" would buy a record set on every check
    assert "WX-SECRET" not in answer["message"]
