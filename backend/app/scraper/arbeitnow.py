"""Read the Arbeitnow list feed. Only the API host receives network requests."""

import asyncio
import ipaddress
import re
import socket
import time
from collections.abc import Awaitable, Callable
from typing import Annotated, Literal
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, field_validator

HOST = "www.arbeitnow.com"
FIRST = f"https://{HOST}/api/job-board-api?page=1"
FEED = re.compile(r"https://www\.arbeitnow\.com(?::443)?/api/job-board-api\?page=[1-9][0-9]*")
LISTING = re.compile(
    r"https://www\.arbeitnow\.(?:com|co\.uk|fr|ch|nl)(?::443)?"
    r"/jobs/companies/[\w-]+/[\w-]+"
)


class BoardError(Exception):
    """A sanitized error suitable for display."""


class BoardLimit(BoardError):
    """The board's request budget has been exhausted."""


class Listing(BaseModel):
    title: str = Field(min_length=1)
    url: str
    company: str | None = Field(default=None, validation_alias="company_name")

    @field_validator("url")
    @classmethod
    def canonical_url(cls, value: str) -> str:
        if not LISTING.fullmatch(value):
            raise ValueError("Unexpected listing destination")
        return value.replace(":443/", "/")


Keyword = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    keyword: Keyword
    period_days: Literal[1, 7, 14] | None = None
    remote_only: bool = False
    description_keywords: list[Keyword] = Field(default_factory=list)


class FeedListing(Listing):
    created_at: int | None = None
    remote: bool | None = None
    description: str | None = None


class Links(BaseModel):
    next: str | None


class Page(BaseModel):
    data: list[FeedListing]
    links: Links


class SearchResults(BaseModel):
    results: list[Listing]
    incomplete_reason: str | None


async def pinned_urls(url: str) -> list[httpx.URL]:
    if not FEED.fullmatch(url):
        raise BoardError("Arbeitnow supplied an unsupported page address. Try again later.")
    answers = await asyncio.get_running_loop().getaddrinfo(
        HOST, 443, type=socket.SOCK_STREAM
    )
    addresses = [ipaddress.ip_address(str(answer[4][0])) for answer in answers]
    if not addresses or any(not ip.is_global or ip.is_multicast or
                            getattr(ip, "ipv4_mapped", None) for ip in addresses):
        raise BoardError("Arbeitnow resolved to an unsafe destination. Check your network.")
    return [httpx.URL(url).copy_with(host=str(ip)) for ip in dict.fromkeys(addresses)]


async def fetch_page(client: httpx.AsyncClient, url: str) -> Page:
    """Pin TLS to an approved IP while verifying the certificate for the board."""
    for attempt in range(2):
        try:
            target = url
            for hop in range(4):
                addresses = await pinned_urls(target)
                address = addresses[attempt % len(addresses)]
                response = await client.get(
                    address, headers={"Host": HOST}, extensions={"sni_hostname": HOST},
                    follow_redirects=False,
                )
                if response.is_redirect:
                    location = response.headers.get("location")
                    if not location or hop == 3:
                        raise BoardError("Arbeitnow returned an invalid redirect. Try again later.")
                    target = urljoin(target, location)
                    continue
                if response.status_code == 429:
                    raise BoardLimit("Arbeitnow reached its request limit (429). Try again later.")
                if response.status_code in (502, 503, 504) and attempt == 0 and "retry-after" not in response.headers:
                    break
                if response.status_code != 200:
                    raise BoardError(f"Arbeitnow returned HTTP {response.status_code}. Try again later.")
                try:
                    return Page.model_validate_json(response.content)
                except ValidationError:
                    raise BoardError("Arbeitnow returned an unexpected feed. Try again later.") from None
        except (httpx.TransportError, OSError) as error:
            if attempt:
                raise BoardError("Could not reach Arbeitnow. Check your connection and retry.") from error
        await asyncio.sleep(1)
    raise BoardError("Arbeitnow is unavailable. Try again later.")


async def collect(search: SearchRequest, read_page: Callable[[str], Awaitable[Page]]) -> SearchResults:
    title_keyword = search.keyword.casefold()
    description_terms = [term.casefold() for term in search.description_keywords]
    now = int(time.time())
    earliest = now - search.period_days * 86400 if search.period_days else None
    results: dict[str, Listing] = {}
    visited: set[str] = set()
    url: str | None = FIRST
    reason = None
    while url is not None:
        if url in visited:
            reason = "Arbeitnow repeated a page. Further results could not be checked."
            break
        visited.add(url)
        try:
            page = await read_page(url)
        except BoardLimit as error:
            reason = str(error)
            break
        for row in page.data:
            if title_keyword not in row.title.casefold() or row.url in results:
                continue
            if search.remote_only and row.remote is not True:
                continue
            if earliest is not None and (row.created_at is None or not earliest <= row.created_at <= now):
                continue
            if description_terms:
                text = BeautifulSoup(row.description or "", "html.parser").get_text(" ", strip=True)
                description = " ".join(text.split()).casefold()
                if not all(term in description for term in description_terms):
                    continue
            results[row.url] = row
            if len(results) == 20:
                return SearchResults(results=list(results.values()), incomplete_reason=None)
        url = page.links.next
        if url is not None and not FEED.fullmatch(url):
            raise BoardError("Arbeitnow returned an unsupported next page. Try again later.")
    return SearchResults(results=list(results.values()), incomplete_reason=reason)


async def search_board(search: SearchRequest) -> SearchResults:
    async with httpx.AsyncClient(trust_env=False, timeout=20) as client:
        async def read_page(url: str) -> Page:
            return await fetch_page(client, url)

        return await collect(search, read_page)
