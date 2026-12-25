"""What an unreviewed no-code plugin may reach: its manifest's hosts, on the public network."""
import asyncio
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

import pytest

from plugins.sdk import PluginError
from services.pluginkit import runner
from services.pluginkit.registry import Plugin, _is_private_host
from services.pluginkit.manifest import Manifest
from utils import public_hosts


@pytest.fixture
def servers():
    """Two local servers on two addresses; /<code>?to=<url> redirects."""
    hits, running = [], []

    def start(address):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                path, _, query = self.path.partition("?")
                hits.append((address, path))
                self.send_response(int(path[1:]) if path[1:].isdigit() else 200)
                for to in parse_qs(query).get("to", []):
                    self.send_header("Location", to)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer((address, 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        running.append(server)
        return server.server_port

    yield start("127.0.0.1"), start("127.0.0.2"), hits
    for server in running:
        server.shutdown()
        server.server_close()


def _plugin(url, source="unreviewed", **query):
    manifest = Manifest.model_validate({"name": "Probe", "accepts": ["username"],
                                        "request": {"url": url, "query": query}})
    return Plugin(id="probe", path=Path("."), manifest=manifest, source=source)


def _send(plugin):
    return asyncio.run(runner.send_request(plugin, "jdoe", "username", plugin.requests()[0]))


@pytest.mark.parametrize("code", [301, 302, 303, 307, 308])
def test_every_redirect_hop_stays_on_the_manifests_hosts(servers, monkeypatch, code):
    allowed, other, hits = servers
    monkeypatch.setattr(public_hosts, "_public", lambda address: True)    # both servers are local
    plugin = _plugin(f"http://127.0.0.1:{allowed}/{code}", to=f"http://127.0.0.2:{other}/secret")
    with pytest.raises(PluginError, match="Blocked"):
        _send(plugin)
    assert [address for address, _ in hits] == ["127.0.0.1"]


@pytest.mark.parametrize("host", ["127.0.0.1", "127.1", "2130706433", "0x7f000001", "localhost.", "[::1]",
                                  "100.64.0.1", "box.home.arpa"])
def test_every_spelling_of_a_local_address_needs_a_review(host):
    assert _is_private_host(host.strip("[]"))
    assert "local network" in _plugin(f"http://{host}/x").blocked()


def test_public_hosts_need_no_review():
    assert not _is_private_host("api.example.com") and not _is_private_host("8.8.8.8")


def test_a_name_that_resolves_here_is_not_reached(servers, monkeypatch):
    allowed, _, hits = servers
    real = socket.getaddrinfo
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, *a, **k: real(
        "127.0.0.1" if host in ("rebind.test", b"rebind.test") else host, *a, **k))     # anyio passes bytes
    plugin = _plugin(f"http://rebind.test:{allowed}/x")
    assert not plugin.blocked()     # the name alone says nothing
    with pytest.raises(PluginError, match="on this computer"):
        _send(plugin)
    assert not hits
    plugin.source = "approved"      # reviewed: the user's own call
    assert _send(plugin).status_code == 200


def test_the_connection_goes_to_the_address_that_was_checked(servers, monkeypatch):
    """A name that answers differently the second time (DNS rebinding) is looked up once."""
    allowed, _, hits = servers
    real, asked = socket.getaddrinfo, []

    def once_then_elsewhere(host, *a, **k):
        if host not in ("rebind.test", b"rebind.test"):
            return real(host, *a, **k)
        asked.append(host)
        return real("127.0.0.1" if len(asked) == 1 else "192.0.2.1", *a, **k)

    monkeypatch.setattr(socket, "getaddrinfo", once_then_elsewhere)
    monkeypatch.setattr(public_hosts, "_public", lambda address: True)
    assert _send(_plugin(f"http://rebind.test:{allowed}/x")).status_code == 200
    assert asked == ["rebind.test"] and hits
