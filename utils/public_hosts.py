"""Pages and pictures named in results are opened by the server: never one on this computer or
its network ("http://192.168.0.1/", a name that resolves there), whoever wrote the link."""
import asyncio
import contextlib
import ipaddress
import socket
from typing import Optional, Union
from urllib.parse import urlsplit

import httpcore
import httpx

from utils.config import get_setting


class NotPublic(ValueError):
    pass


PRIVATE_NETWORKS = ("0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12",
                    "192.168.0.0/16", "::1/128", "fc00::/7", "fe80::/10")


def scans_private() -> bool:
    """SCAN_PRIVATE_NETWORKS: the operator looks into their own network."""
    return str(get_setting("SCAN_PRIVATE_NETWORKS") or "").strip().lower() == "true"


def httpx_deny_args() -> list[str]:
    """For ProjectDiscovery's httpx: a looked-up domain that points (or redirects) here
    or into the local network is not visited."""
    return [] if scans_private() else ["-deny", ",".join(PRIVATE_NETWORKS)]


def literal_address(host: str) -> Optional[Union[ipaddress.IPv4Address, ipaddress.IPv6Address]]:
    """The address a host is written as, in any spelling a connection accepts
    ("127.1", "2130706433" and "0x7f000001" are all 127.0.0.1), or None for a name."""
    host = host.strip("[]").split("%")[0].rstrip(".")
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        pass
    try:
        return ipaddress.ip_address(socket.inet_aton(host))
    except (OSError, ValueError):
        return None


def _public(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address.split("%")[0])
    except ValueError:
        return False
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return ip.is_global and not ip.is_multicast


async def check_public(url: str) -> list[str]:
    """The host's addresses; raises NotPublic unless the URL is http(s) on a public host."""
    try:
        parts = urlsplit(url)
        host, port = parts.hostname, parts.port
    except ValueError as e:
        raise NotPublic("Not a web address") from e
    if parts.scheme not in ("http", "https") or not host:
        raise NotPublic("Not a web address")
    try:
        found = await asyncio.get_running_loop().getaddrinfo(host, port or 443, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError) as e:
        raise NotPublic(f"{host} can't be found") from e
    if not found or not all(_public(info[4][0]) for info in found):
        raise NotPublic(f"{host} is on this computer or its network")
    return [info[4][0] for info in found]


class _PublicBackend(httpcore.AsyncNetworkBackend):
    """Connects only to public addresses: the name is looked up once and the connection goes
    to the address that was checked, so a second answer (DNS rebinding) can't change it."""

    def __init__(self):
        from httpcore._backends.auto import AutoBackend
        self._backend = AutoBackend()

    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        try:
            found = await asyncio.wait_for(
                asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM), timeout)
        except asyncio.TimeoutError as e:
            raise httpcore.ConnectTimeout(f"{host}: the name lookup took too long") from e
        except (OSError, UnicodeError) as e:
            raise httpcore.ConnectError(f"{host} can't be found") from e
        addresses = [info[4][0] for info in found]
        if not addresses or not all(_public(address) for address in addresses):
            raise NotPublic(f"{host} is on this computer or its network")
        for i, address in enumerate(addresses):
            try:                # TLS still asks for and checks the name, not this address
                return await self._backend.connect_tcp(address, port, timeout, local_address, socket_options)
            except (httpcore.ConnectError, httpcore.ConnectTimeout):
                if i == len(addresses) - 1:
                    raise

    async def connect_unix_socket(self, path, timeout=None, socket_options=None):
        raise NotPublic("Local sockets aren't public")

    async def sleep(self, seconds):
        await self._backend.sleep(seconds)


def public_transport() -> httpx.AsyncHTTPTransport:
    """A transport that reaches public addresses only, raising NotPublic otherwise. It
    goes directly: proxies from the environment would look names up themselves."""
    transport = httpx.AsyncHTTPTransport()
    transport._pool._network_backend = _PublicBackend()     # httpx has no option for this
    return transport


async def _check_request(request: httpx.Request) -> None:
    await check_public(str(request.url))


def public_client(**options) -> httpx.AsyncClient:
    """An httpx client that reaches public addresses only, redirects too."""
    return httpx.AsyncClient(event_hooks={"request": [_check_request]}, follow_redirects=True, max_redirects=5,
                             transport=public_transport(), **options)


async def _public_stream(host: str, port: int) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """A connection to the address that was checked."""
    addresses = await check_public(f"http://{f'[{host}]' if ':' in host else host}:{port}/")
    for i, address in enumerate(addresses):
        try:
            return await asyncio.open_connection(address, port)
        except OSError:
            if i == len(addresses) - 1:
                raise
    raise NotPublic(f"{host} can't be found")


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    with contextlib.suppress(OSError):
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    writer.close()


async def _relay(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    """One connection of public_proxy: a CONNECT tunnel, or one plain HTTP request."""
    out = None
    try:
        head = await reader.readuntil(b"\r\n\r\n")
        request, *headers = head[:-4].split(b"\r\n")
        method, target, version = request.decode("latin-1").split(" ", 2)
        if method == "CONNECT":
            parts = urlsplit("//" + target)
            source, out = await _public_stream(parts.hostname or "", parts.port or 443)
            writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
        else:
            parts = urlsplit(target)
            source, out = await _public_stream(parts.hostname or "", parts.port or 80)
            path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
            # closed after the answer: the next request may be for another host
            kept = [h for h in headers if not h.lower().startswith((b"connection:", b"proxy-connection:", b"upgrade:"))]
            out.write(b"\r\n".join([f"{method} {path} {version}".encode("latin-1"), *kept, b"Connection: close"])
                      + b"\r\n\r\n")
        upload = asyncio.create_task(_pipe(reader, out))
        try:
            await _pipe(source, writer)
        finally:
            upload.cancel()
    except NotPublic:
        writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
    except (OSError, ValueError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
        pass
    finally:
        if out:
            out.close()
        writer.close()


@contextlib.asynccontextmanager
async def public_proxy():
    """A proxy on this computer that reaches public addresses only, for a browser (which
    looks names up itself): yields its URL."""
    connections: set[asyncio.Task] = set()

    async def handle(reader, writer):
        connections.add(asyncio.current_task())
        with contextlib.suppress(asyncio.CancelledError):
            await _relay(reader, writer)
        connections.discard(asyncio.current_task())

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    try:
        yield f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
    finally:
        server.close()
        for task in list(connections):
            task.cancel()
        await server.wait_closed()
