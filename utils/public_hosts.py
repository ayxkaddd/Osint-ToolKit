"""Pages and pictures named in results are opened by the server: never one on this computer or
its network ("http://192.168.0.1/", a name that resolves there), whoever wrote the link."""
import asyncio
import ipaddress
import socket
from urllib.parse import urlsplit

import httpx


class NotPublic(ValueError):
    pass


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
