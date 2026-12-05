"""WHOIS from this computer (RDAP, port 43), the remote server as a choice, proxies."""
import asyncio
import json
import struct

import httpx
import pytest
from fastapi import HTTPException

from services import whois_local, whois_service

REGISTRY = {
    "objectClassName": "domain", "ldhName": "EXAMPLE-OWNER.COM",
    "status": ["client transfer prohibited"],
    "events": [{"eventAction": "registration", "eventDate": "2015-03-01T10:00:00Z"},
               {"eventAction": "expiration", "eventDate": "2030-03-01T10:00:00Z"},
               {"eventAction": "last changed", "eventDate": "2024-01-01T00:00:00Z"}],
    "nameservers": [{"ldhName": "NS1.HOST.TEST"}, {"ldhName": "ns2.host.test."}],
    "entities": [{"roles": ["registrar"], "vcardArray": ["vcard", [["fn", {}, "text", "Good Registrar LLC"]]],
                  "entities": [{"roles": ["abuse"], "vcardArray": ["vcard", [
                      ["email", {}, "text", "abuse@registrar.test"]]]}]}],
    "links": [{"rel": "related", "type": "application/rdap+json",
               "href": "https://rdap.registrar.test/domain/example-owner.com"}],
}
REGISTRAR = {"ldhName": "example-owner.com", "entities": [
    {"roles": ["registrant"], "vcardArray": ["vcard", [["fn", {}, "text", "Jane Owner"],
                                                       ["org", {}, "text", "Owner Shop Ltd"],
                                                       ["email", {}, "text", "jane@owner-shop.test"],
                                                       ["adr", {"cc": "UA"}, "text", ["", "", "", "", "", "", ""]]]]},
    {"roles": ["registrar"], "vcardArray": ["vcard", [["fn", {}, "text", "Good Registrar LLC"]]]}]}

WHOIS_TEXT = """domain:        owner-shop.ua
registrant:    owner-shop
mnt-by:        ua.imena
nserver:       ns1.host.test
status:        ok
created:       2010-05-01 12:00:00+03
expires:       2030-05-01 12:00:00+03
organization:  Owner Shop Ltd
e-mail:        jane@owner-shop.test
"""


@pytest.fixture
def rdap(monkeypatch):
    """A stand-in for RDAP servers; ``answers`` maps a URL to (status, JSON)."""
    state = {"answers": {}, "requests": []}

    def answer(request):
        state["requests"].append((str(request.url), request.extensions.get("proxy")))
        status, body = state["answers"].get(str(request.url), (404, {}))
        return httpx.Response(status, json=body)

    real = httpx.AsyncClient

    def client(**kwargs):
        state.setdefault("proxies", []).append(kwargs.pop("proxy", None))
        return real(transport=httpx.MockTransport(answer), **kwargs)

    monkeypatch.setattr(whois_local.httpx, "AsyncClient", client)

    async def services():
        return {"com": "https://rdap.registry.test/"}

    monkeypatch.setattr(whois_local, "_bootstrap_services", services)
    monkeypatch.setattr(whois_local, "use_proxy", lambda: False)
    return state


def test_rdap_with_the_registrars_record(rdap):
    rdap["answers"]["https://rdap.registry.test/domain/example-owner.com"] = (200, REGISTRY)
    rdap["answers"]["https://rdap.registrar.test/domain/example-owner.com"] = (200, REGISTRAR)
    result = asyncio.run(whois_local.lookup("https://Example-Owner.com/path"))
    assert result["source"] == "rdap" and result["via"] == "direct"
    assert result["registrar"] == "Good Registrar LLC"
    assert result["registrant"] == "Owner Shop Ltd" and result["email"] == "jane@owner-shop.test"
    assert result["abuse_email"] == "abuse@registrar.test"
    assert result["creation_date"] == "2015-03-01T10:00:00Z" and result["updated_date"] == "2024-01-01T00:00:00Z"
    assert result["nameservers"] == ["ns1.host.test", "ns2.host.test"]
    assert result["registrant_country"] == "UA"
    # the NS page reads the RDAP answer itself: the registrar's contacts are in it
    assert "jane@owner-shop.test" in result["domain_raw_text"]


def test_an_unregistered_domain_says_so(rdap):
    with pytest.raises(whois_local.WhoisLookupError) as raised:
        asyncio.run(whois_local.lookup("nobody-has-this.com"))
    assert raised.value.not_found


@pytest.mark.parametrize("value", ["8.8.8.8", "not a domain", "a"])
def test_only_domains_are_looked_up(value):
    with pytest.raises(whois_local.WhoisLookupError):
        whois_local.clean_domain(value)


def test_port_43_for_tlds_without_rdap(monkeypatch):
    asked = []

    async def query(server, query, proxy):
        asked.append((server, query))
        return "refer: whois.ua\n" if server == whois_local.IANA_WHOIS else WHOIS_TEXT

    async def services():
        return {}

    monkeypatch.setattr(whois_local, "_whois_query", query)
    monkeypatch.setattr(whois_local, "_bootstrap_services", services)
    monkeypatch.setattr(whois_local, "use_proxy", lambda: False)
    monkeypatch.setattr(whois_local, "_whois_servers", {})
    result = asyncio.run(whois_local.lookup("owner-shop.ua"))
    assert asked == [("whois.iana.org", "ua"), ("whois.ua", "owner-shop.ua")]
    assert result["source"] == "whois" and result["email"] == "jane@owner-shop.test"
    assert result["domain_raw_text"] == WHOIS_TEXT


class _FakePool:
    def __init__(self, urls):
        self.urls = list(urls)
        self.reports = []

    def enabled(self):
        return True

    def pick(self, exclude=(), schemes=None):
        return next((u for u in self.urls if u not in exclude), None)

    def acquire(self, url):
        return None

    def release(self, proxy):
        pass

    def report(self, url, ok, latency=0.0):
        self.reports.append((url, ok))


def _with_pool(monkeypatch, urls):
    from utils import proxy_transport
    pool = _FakePool(urls)
    monkeypatch.setattr(proxy_transport, "pool", pool)
    monkeypatch.setattr(whois_local, "use_proxy", lambda: True)
    return pool


def test_through_a_proxy_then_direct_when_none_answers(monkeypatch):
    pool = _with_pool(monkeypatch, ["socks5://bad.test:1", "http://bad2.test:2"])
    tried = []

    async def send(proxy):
        tried.append(proxy)
        if proxy:
            raise whois_local.WhoisLookupError("proxy down")
        return "answer"

    assert asyncio.run(whois_local.through_proxy(send)) == ("answer", "direct")
    assert tried == ["socks5://bad.test:1", "http://bad2.test:2", None]
    assert pool.reports == [("socks5://bad.test:1", False), ("http://bad2.test:2", False)]


def test_a_proxy_that_answers_is_used(monkeypatch):
    _with_pool(monkeypatch, ["socks5://good.test:1"])

    async def send(proxy):
        return f"via {proxy}"

    assert asyncio.run(whois_local.through_proxy(send)) == ("via socks5://good.test:1", "proxy")


def test_not_registered_is_an_answer_not_a_proxy_failure(monkeypatch):
    _with_pool(monkeypatch, ["socks5://good.test:1", "socks5://other.test:1"])
    tried = []

    async def send(proxy):
        tried.append(proxy)
        raise whois_local.WhoisLookupError("not registered", not_found=True)

    with pytest.raises(whois_local.WhoisLookupError):
        asyncio.run(whois_local.through_proxy(send))
    assert tried == ["socks5://good.test:1"]


# ---- the tunnel through http and SOCKS proxies, against small local stand-ins ----

async def _whois_server(reader, writer):
    query = await reader.readline()
    writer.write(b"answer for " + query.strip())
    await writer.drain()
    writer.close()


async def _relay(reader, writer, host, port):
    target_reader, target_writer = await asyncio.open_connection(host, port)

    async def pipe(src, dst):
        while data := await src.read(4096):
            dst.write(data)
            await dst.drain()
        dst.close()

    await asyncio.gather(pipe(reader, target_writer), pipe(target_reader, writer))


def _proxy_handler(kind, whois_port, seen):
    async def handle(reader, writer):
        if kind == "http":
            request = await reader.readline()
            seen.append(request.decode().strip())
            while (await reader.readline()).strip():
                pass
            writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
        else:  # socks5, no login
            assert (await reader.readexactly(3)) == b"\x05\x01\x00"
            writer.write(b"\x05\x00")
            head = await reader.readexactly(5)
            name = await reader.readexactly(head[4])
            (port,) = struct.unpack(">H", await reader.readexactly(2))
            seen.append(f"{name.decode()}:{port}")
            writer.write(b"\x05\x00\x00\x01" + bytes(4) + b"\x00\x00")
        await writer.drain()
        await _relay(reader, writer, "127.0.0.1", whois_port)
    return handle


@pytest.mark.parametrize("kind", ["http", "socks5"])
def test_whois_through_a_proxy_tunnel(kind):
    async def run():
        seen = []
        whois = await asyncio.start_server(_whois_server, "127.0.0.1", 0)
        whois_port = whois.sockets[0].getsockname()[1]
        proxy = await asyncio.start_server(_proxy_handler(kind, whois_port, seen), "127.0.0.1", 0)
        proxy_port = proxy.sockets[0].getsockname()[1]
        reader, writer = await whois_local.open_tunnel("whois.example.test", 43, f"{kind}://127.0.0.1:{proxy_port}")
        writer.write(b"owner-shop.ua\r\n")
        await writer.drain()
        answer = await reader.read()
        writer.close()
        whois.close()
        proxy.close()
        return seen, answer

    seen, answer = asyncio.run(run())
    assert answer == b"answer for owner-shop.ua"
    assert seen == (["CONNECT whois.example.test:43 HTTP/1.1"] if kind == "http" else ["whois.example.test:43"])


# ---- where lookups run ----

def test_local_is_the_default(monkeypatch):
    monkeypatch.setattr(whois_service, "get_setting", lambda key, default=None: None)
    assert whois_service.whois_source() == "local"
    called = []

    async def local(domain):
        called.append(domain)
        return {"source": "rdap"}

    monkeypatch.setattr(whois_local, "lookup", local)
    assert asyncio.run(whois_service.WhoisService().lookup_whois("example.com")) == {"source": "rdap"}
    assert called == ["example.com"]


def test_local_errors_become_http_errors(monkeypatch):
    monkeypatch.setattr(whois_service, "get_setting", lambda key, default=None: None)

    async def missing(domain):
        raise whois_local.WhoisLookupError("not registered", not_found=True)

    monkeypatch.setattr(whois_local, "lookup", missing)
    with pytest.raises(HTTPException) as raised:
        asyncio.run(whois_service.WhoisService().lookup_whois("example.com"))
    assert raised.value.status_code == 404


def test_the_remote_server_when_chosen(monkeypatch):
    settings = {"WHOIS_SOURCE": "remote"}
    monkeypatch.setattr(whois_service, "get_setting", lambda key, default=None: settings.get(key, default))
    monkeypatch.setattr(whois_local, "use_proxy", lambda: False)
    sent = []

    def answer(request):
        sent.append((str(request.url), json.loads(request.content)))
        return httpx.Response(200, json={"records": {"domain": {"rawText": json.dumps(REGISTRY)}},
                                         "registrar": {"provider": "Good Registrar LLC"}})

    real = httpx.AsyncClient
    monkeypatch.setattr(whois_service.httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(answer), **{k: v for k, v in kw.items()
                                                                                     if k != "proxy"}))
    result = asyncio.run(whois_service.WhoisService().lookup_whois("Example-Owner.com"))
    assert sent == [(f"http://{whois_service.REMOTE_WHOIS}/api/whois/", {"address": "example-owner.com"})]
    assert result["source"] == "remote" and result["registrar"] == "Good Registrar LLC"


def test_settings_offer_the_choices(client):
    fields = {f["key"]: f for m in client.get("/api/settings").json()["modules"] for f in m["fields"]}
    assert fields["WHOIS_SOURCE"]["type"] == "select" and fields["WHOIS_SOURCE"]["display"] == "local"
    assert [o[0] for o in fields["WHOIS_SOURCE"]["options"]] == ["local", "remote"]
    assert fields["WHOIS_PROXY"]["type"] == "checkbox" and fields["WHOIS_PROXY"]["display"] == "false"

    assert client.post("/api/settings/update", json={"WHOIS_SOURCE": "elsewhere"}).status_code == 400
    assert client.post("/api/settings/update", json={"WHOIS_PROXY": "maybe"}).status_code == 400
    try:
        assert client.post("/api/settings/update", json={"WHOIS_SOURCE": "remote", "WHOIS_PROXY": "true"}).status_code == 200
        assert client.get("/api/ns/whois-source").json() == {"source": "remote", "proxy": True,
                                                              "remote": whois_service.REMOTE_WHOIS}
    finally:
        client.post("/api/settings/update", json={"WHOIS_SOURCE": "local", "WHOIS_PROXY": "false"})
