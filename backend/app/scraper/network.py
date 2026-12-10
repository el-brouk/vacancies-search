"""Connect only to public addresses of the exact approved feed host."""

import asyncio
import ipaddress
import re
import socket
from email.utils import parsedate_to_datetime
from time import time
from urllib.parse import urljoin

import httpx


class BoardError(Exception):
    """A sanitized error suitable for display."""

    retry_after: float = 0


class BoardAccessDenied(BoardError):
    """The board rejected authentication or permission."""


class UnsafeDestination(BoardError):
    """A destination resolves outside the permitted public address space."""


class BoardLimit(BoardError):
    """The board's request budget has been exhausted."""


def retry_delay(value: str | None) -> float:
    if value is None:
        return 0
    if re.fullmatch(r"[0-9]+", value):
        return float(value)
    try:
        deadline = parsedate_to_datetime(value)
        if deadline.tzinfo is not None:
            return max(0, deadline.timestamp() - time())
    except (ValueError, TypeError, OverflowError):
        pass
    return 0


async def pinned_urls(url: str, feed: re.Pattern[str], host: str, name: str) -> list[httpx.URL]:
    if not feed.fullmatch(url):
        raise BoardError(f"{name} supplied an unsupported page address. Try again later.")
    answers = await asyncio.get_running_loop().getaddrinfo(
        host + ".", 443, type=socket.SOCK_STREAM
    )
    addresses = [ipaddress.ip_address(str(answer[4][0])) for answer in answers]
    if not addresses or any(not ip.is_global or ip.is_multicast or ip.is_reserved
                            or (isinstance(ip, ipaddress.IPv6Address) and
                                (ip.is_site_local or ip.ipv4_mapped or ip.sixtofour or ip.teredo))
                            for ip in addresses):
        raise UnsafeDestination(f"{name} resolved to an unsafe destination. Check your network.")
    return [httpx.URL(url).copy_with(host=str(ip)) for ip in dict.fromkeys(addresses)]


async def fetch_feed(client: httpx.AsyncClient, url: str, feed: re.Pattern[str], host: str, name: str) -> bytes:
    """Pin TLS to an approved IP while verifying the certificate for the board."""
    for attempt in range(2):
        try:
            target = url
            for hop in range(4):
                addresses = await pinned_urls(target, feed, host, name)
                address = addresses[attempt % len(addresses)]
                response = await client.get(
                    address, headers={"Host": host}, extensions={"sni_hostname": host},
                    follow_redirects=False,
                )
                if response.is_redirect:
                    location = response.headers.get("location")
                    if not location or hop == 3:
                        raise BoardError(f"{name} returned an invalid redirect. Try again later.")
                    target = urljoin(target, location)
                    continue
                if response.status_code in (502, 503, 504) and attempt == 0 and "retry-after" not in response.headers:
                    break
                if response.status_code != 200:
                    if response.status_code == 429:
                        error = BoardLimit(f"{name} reached its request limit (429). Try again later.")
                    elif response.status_code in {401, 403}:
                        error = BoardAccessDenied(f"{name} restricted feed access (HTTP {response.status_code}). Open the saved board page in your browser to search.")
                    else:
                        error = BoardError(f"{name} returned HTTP {response.status_code}. Try again later.")
                    error.retry_after = retry_delay(response.headers.get("retry-after"))
                    raise error
                return response.content
        except (httpx.TransportError, OSError) as error:
            if attempt:
                raise BoardError(f"Could not reach {name}. Check your connection and retry.") from error
        await asyncio.sleep(1)
    raise BoardError(f"{name} is unavailable. Try again later.")
