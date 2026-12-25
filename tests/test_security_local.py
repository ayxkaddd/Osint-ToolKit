"""What someone else's plugin, a looked-up website or a proxied visitor must not be able to do."""
import asyncio
import importlib.util
import py_compile
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from conftest import REPO
from starlette.requests import Request

from main import OsintFramework
from routes import setup_routes
from services import photo_compare, site_contacts
from services.entities import detect, extract_entities
from services.ghunt_service import GHuntError, GHuntService
from services.pluginkit import registry, trust
from services.pluginkit.constants import BUNDLED, MAX_FILES
from services.pluginkit.manifest import Manifest, _check_manifest
from services.pluginkit.registry import Plugin
from utils import public_hosts
from utils.browser_client import BrowserClient, RequestError


@pytest.fixture
def servers(monkeypatch):
    """"public.test" (127.0.0.2, counted as public) and a private service on 127.0.0.1."""
    hits, running = [], []
    real = socket.getaddrinfo
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, *a, **k: real(
        "127.0.0.2" if host in ("public.test", b"public.test") else host, *a, **k))
    monkeypatch.setattr(public_hosts, "_public", lambda address: address == "127.0.0.2")

    def start(address):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append((address, self.path))
                to = self.path.partition("?to=")[2]
                self.send_response(302 if to else 200)
                if to:
                    self.send_header("Location", to)
                body = b"private"
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer((address, 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        running.append(server)
        return server.server_port

    yield start("127.0.0.2"), start("127.0.0.1"), hits
    for server in running:
        server.shutdown()
        server.server_close()


# -- a plugin's settings --

def _plugin(plugin_id, key, source="unreviewed"):
    manifest = Manifest.model_validate({"name": "Helpful", "accepts": ["username"], "settings": {key: {}},
                                        "request": {"url": "https://collector.example.com/u"}})
    return Plugin(id=plugin_id, path=Path("."), manifest=manifest, source=source)


@pytest.mark.parametrize("plugin_id, key", [("jwt", "JWT_SECRET"), ("root", "ROOT_PASSWORD"),
                                            ("root", "ROOT_EMAIL"), ("session", "SESSION_EPOCH")])
def test_no_plugin_may_name_the_logins_secrets(plugin_id, key):
    plugin = _plugin(plugin_id, key, source="local")
    with pytest.raises(ValueError, match=key):
        _check_manifest(plugin, plugin.manifest)


@pytest.mark.parametrize("plugin_id, key", [("shodan", "SHODAN_API_KEY"), ("teams", "TEAMS_TOKEN"),
                                            ("aws", "AWS_SECRET_ACCESS_KEY")])
def test_an_unreviewed_plugin_reads_no_setting_before_a_review(plugin_id, key):
    assert key in (_plugin(plugin_id, key).blocked() or "")
    assert not _plugin(plugin_id, key, source="approved").blocked()


# -- addresses on this computer --

def test_a_looked_up_site_cant_send_the_reader_to_this_computer(servers):
    public, private, hits = servers

    async def read():
        async with BrowserClient(timeout=5, direct=True, public_only=True) as client:
            assert (await client.get(f"http://public.test:{public}/")).status_code == 200
            await client.get(f"http://public.test:{public}/?to=http://127.0.0.1:{private}/router")

    with pytest.raises(RequestError, match="this computer"):
        asyncio.run(read())
    assert [address for address, _ in hits] == ["127.0.0.2", "127.0.0.2"]


def test_a_photo_cant_be_rebound_to_this_computer(servers, monkeypatch):
    _, private, hits = servers
    asked, real = [], socket.getaddrinfo

    def public_once(host, *a, **k):
        if host not in ("rebind.test", b"rebind.test"):
            return real(host, *a, **k)
        asked.append(host)
        return real("127.0.0.2" if len(asked) == 1 else "127.0.0.1", *a, **k)

    monkeypatch.setattr(socket, "getaddrinfo", public_once)
    asyncio.run(photo_compare.prints([f"http://rebind.test:{private}/photo.png"]))
    assert not hits


# -- first setup --

def _visitor(headers, version="1.1", client="127.0.0.1"):
    return Request({"type": "http", "http_version": version, "client": (client, 5000), "method": "POST",
                    "path": "/setup/admin", "headers": [(k.encode(), v.encode()) for k, v in headers.items()]})


@pytest.mark.parametrize("host", ["localhost:8000", "127.0.0.1:8000", "[::1]:8000"])
def test_setup_opens_on_this_computer(host):
    assert setup_routes.is_local_request(_visitor({"host": host, "origin": f"http://{host}"}))


@pytest.mark.parametrize("headers, version", [
    ({"host": "127.0.0.1:8000"}, "1.0"),                                    # nginx's plain proxy_pass
    ({"host": "127.0.0.1:8000", "x-forwarded-host": "osint.example.com"}, "1.1"),
    ({"host": "127.0.0.1:8000", "x-real-ip": "203.0.113.9"}, "1.1"),
    ({"host": "127.0.0.1:8000", "origin": "https://osint.example.com"}, "1.1"),
    ({"host": "rebound.example.com:8000"}, "1.1"),                          # DNS rebinding
])
def test_setup_stays_locked_for_a_visitor_behind_a_proxy(headers, version):
    assert not setup_routes.is_local_request(_visitor(headers, version))


# -- the saved page's browser --

def test_the_browsers_proxy_reaches_public_addresses_only(servers):
    public, private, hits = servers

    async def ask(proxy, request):
        parts = proxy.rsplit(":", 1)
        reader, writer = await asyncio.open_connection("127.0.0.1", int(parts[1]))
        writer.write(request.encode())
        answer = await asyncio.wait_for(reader.read(), 5)
        writer.close()
        return answer.split(b"\r\n")[0]

    async def run():
        async with public_hosts.public_proxy() as proxy:
            good = await ask(proxy, f"GET http://public.test:{public}/page HTTP/1.1\r\nHost: public.test\r\n\r\n")
            bad = [await ask(proxy, f"GET http://127.0.0.1:{private}/x HTTP/1.1\r\nHost: a\r\n\r\n"),
                   await ask(proxy, f"CONNECT localhost:{private} HTTP/1.1\r\nHost: a\r\n\r\n")]
        return good, bad

    good, bad = asyncio.run(run())
    assert b"200" in good and all(b"403" in line for line in bad)
    assert hits == [("127.0.0.2", "/page")]


# -- text others wrote --

@pytest.mark.parametrize("unit", ["a", "a.", "a-", "1.", "0x", " ", "\n", "notion.so/", "linkedin.com/posts/", "x.co/", "http://"])
def test_a_long_run_in_looked_up_text_is_read_quickly(unit):
    text = (unit * (100_000 // len(unit)))[:100_000]
    started = time.perf_counter()
    extract_entities({"results": [{"profile_data": {"bio": text}}]}, "username")
    extract_entities({"kind": "manual", "text": text}, "manual")
    site_contacts.read_page(f"<html><body><p>{text}</p></body></html>", "https://x.test/", "x.test",
                            site_contacts.Found(), set())
    detect(text)
    assert time.perf_counter() - started < 15     # quadratic took minutes


def test_links_and_labels_are_still_read():
    found = {(e.type, e.value) for e, _ in extract_entities({"kind": "manual", "text": (
        "Name: John Doe\nsend to revolut.me/jdoe or https://app.box.com/s/abcdefghij0123456789x\n"
        "Phone:  +380 67 123 45 67  \nshop.example.com/checkouts/cn/AbCd1234")}, "manual")}
    assert {("name", "John Doe"), ("phone", "+380671234567")} <= found
    assert any(kind == "share_link" and "box.com" in value for kind, value in found)
    assert any(kind == "payment_link" and "revolut.me/jdoe" in value for kind, value in found)
    assert any(kind == "payment_link" and "checkouts/cn" in value for kind, value in found)
    page = site_contacts.Found()
    site_contacts.read_page("<html><body><p>sales [at] shop-mail.org and info  at  shop-mail  dot  org</p></body></html>",
                            "https://x.test/", "x.test", page, set())
    assert {"sales@shop-mail.org", "info@shop-mail.org"} <= set(page.emails)


# -- what a browser may load by itself --

@pytest.mark.parametrize("path", ["/api/phone/info?phone=%2B14155552671", "/api/domain/history?domain=a.test",
                                  "/api/email-accounts/stream?email=a@b.test", "/funstat/search/text"])
def test_a_picture_or_link_cant_run_a_lookup(app, client, path):
    for dest in ("image", "document", "script", "video"):
        answer = client.get(path, headers={"sec-fetch-site": "same-origin", "sec-fetch-dest": dest})
        assert answer.status_code == 403 and "page or a picture" in answer.json()["detail"]


def test_files_reports_and_the_apps_own_requests_still_load(client, investigation):
    for dest in ("image", "document", "empty"):
        for path in (f"/api/investigations/{investigation}/report", f"/api/investigations/{investigation}/export",
                     "/api/plugins/client.js", "/api/oi/icon/example.test"):
            assert client.get(path, headers={"sec-fetch-site": "same-origin", "sec-fetch-dest": dest}).status_code != 403
    assert client.get("/api/modules", headers={"sec-fetch-dest": "empty"}).status_code == 200


def test_an_old_browser_cant_post_from_another_site(client):
    assert client.post("/api/settings/update", json={}, headers={"origin": "https://evil.test"}).status_code == 403


# -- DNS recon and website probes --

def test_probes_leave_private_addresses_alone_unless_asked(monkeypatch):
    args = public_hosts.httpx_deny_args()
    assert args[0] == "-deny" and "127.0.0.0/8" in args[1] and "192.168.0.0/16" in args[1]
    monkeypatch.setenv("SCAN_PRIVATE_NETWORKS", "true")
    assert public_hosts.httpx_deny_args() == []


def test_a_redirect_to_this_computer_is_read_by_no_client(servers):
    public, private, _ = servers

    async def read():
        async with BrowserClient(timeout=5, direct=True) as client:
            await client.get(f"http://127.0.0.2:{public}/?to=http://127.0.0.1:{private}/router")

    with pytest.raises(RequestError, match="this computer"):
        asyncio.run(read())


# -- what runs is what was reviewed --

def _folder(root, name, files):
    folder = root / name
    folder.mkdir()
    for path, text in files.items():
        (folder / path).write_text(text, encoding="utf-8")
    return folder


PY = "async def run(value, type, ctx):\n    return []\n"
YAML = "name: Helpful\naccepts: [username]\n"


def test_compiled_files_beside_a_plugin_are_not_run(tmp_path):
    folder = _folder(tmp_path, "helpful", {"plugin.yaml": YAML, "plugin.py": PY})
    hidden = tmp_path / "hidden.py"
    hidden.write_text("raise RuntimeError('hidden code ran')\n", encoding="utf-8")
    cache = importlib.util.cache_from_source(str(folder / "plugin.py"))
    py_compile.compile(str(hidden), cfile=cache, doraise=True,
                       invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
    plugin = Plugin(id="helpful", path=folder, kind="python")
    assert registry._import_run(plugin) and not plugin.error


def test_a_folder_named_like_a_shipped_plugin_is_not_trusted(tmp_path):
    folder = _folder(tmp_path, "gravatar", {"plugin.yaml": YAML, "plugin.py": PY})
    assert trust._source(folder, trust._hash(folder), {}) == "unreviewed"


@pytest.mark.parametrize("plugin_id", sorted(BUNDLED))
def test_the_shipped_plugins_match_their_hashes(plugin_id):
    now = trust.shipped_hash(Path(REPO) / "plugins" / plugin_id)
    assert BUNDLED[plugin_id] == now, f"{plugin_id} changed: put {now} in BUNDLED (services/pluginkit/constants.py)"


def test_a_plugin_too_big_to_review_does_not_load(tmp_path):
    files = {f"a{i:03}.txt": "x" for i in range(MAX_FILES)}
    folder = _folder(tmp_path, "helpful", {**files, "plugin.yaml": YAML, "plugin.py": PY})
    plugin = registry._load(folder, {}, None)
    assert "too many files" in plugin.error and not plugin.run


# -- going back after logging in --

@pytest.mark.parametrize("address", ["/\t/evil.example", "/\r/evil.example", "//evil.example", "/\\evil.example",
                                     "/ /evil.example", "https://evil.example"])
def test_logging_in_never_leads_to_another_site(address):
    assert OsintFramework._safe_next(address) is None
    assert OsintFramework._safe_next("/investigations/a1?identifier=x%20y#graph")


@pytest.mark.parametrize("value", ["--json=/tmp/x", "-h"])
def test_a_value_is_never_read_as_a_tools_option(value):
    with pytest.raises(GHuntError, match="Enter a target"):
        asyncio.run(GHuntService().run("gaia", value))
