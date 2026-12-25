"""Pages and pictures named in results are opened by the server: never one on this computer or
its network ("http://192.168.0.1/", a name that resolves there), whoever wrote the link."""
import asyncio
import ipaddress
import socket
from typing import Optional, Union
from urllib.parse import urlsplit

import httpcore
import httpx


class NotPublic(ValueError):
    pass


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


async def check_public(url: str) -> None:
    """Raises NotPublic unless the address is http(s) on a public host."""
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


async def _check_request(request: httpx.Request) -> None:
    await check_public(str(request.url))


def public_client(**options) -> httpx.AsyncClient:
    """An httpx client that checks every request, redirects too."""
    return httpx.AsyncClient(event_hooks={"request": [_check_request]}, follow_redirects=True, max_redirects=5, **options)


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
