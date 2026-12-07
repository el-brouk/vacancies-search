"""Read the Arbeitnow list feed. Only the API host receives network requests."""

import re
from collections.abc import Awaitable, Callable
from typing import Literal

import httpx
from pydantic import BaseModel, ValidationError, field_validator

from app.scraper.network import BoardError, BoardLimit, fetch_feed

from app.scraper.search import FilterableListing, ListingLinks, OrderedMatches, Scope, SearchRequest, SearchResults, listing_matcher

HOST = "www.arbeitnow.com"
EMPLOYER = re.compile(r"/jobs/companies/[\w-]+")
FIRST = f"https://{HOST}/api/job-board-api?page=1"
FEED = re.compile(r"https://www\.arbeitnow\.com(?::443)?/api/job-board-api\?page=[1-9][0-9]*")
LISTING = ListingLinks(hosts=tuple(f"www.arbeitnow.{suffix}" for suffix in ("com", "co.uk", "fr", "ch", "nl")),
                       path="/jobs/companies/{slug}/{slug}")


class FeedListing(FilterableListing):
    site: Literal["arbeitnow"] = "arbeitnow"

    @field_validator("url")
    @classmethod
    def canonical_url(cls, value: str) -> str:
        return LISTING.canonical(value)


class Links(BaseModel):
    next: str | None


class Page(BaseModel):
    data: list[FeedListing]
    links: Links


async def fetch_page(client: httpx.AsyncClient, url: str) -> Page:
    data = await fetch_feed(client, url, FEED, HOST, "Arbeitnow")
    try:
        return Page.model_validate_json(data)
    except ValidationError:
        raise BoardError("Arbeitnow returned an unexpected feed. Try again later.") from None


async def collect(search: SearchRequest, read_page: Callable[[str], Awaitable[Page]]) -> SearchResults:
    return await collect_scopes(search, read_page, [Scope()])


def employer_scope(path: str) -> Scope | None:
    if EMPLOYER.fullmatch(path.rstrip("/")):
        prefix = f"https://{HOST}{path.rstrip('/')}/"
        return Scope(lambda row: row.url.startswith(prefix))
    return None


async def collect_scopes(search: SearchRequest, read_page: Callable[[str], Awaitable[Page]],
                         scopes: list[Scope]) -> SearchResults:
    matches = listing_matcher(search)
    results = OrderedMatches(scopes)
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
        except BoardError as error:
            if not results.results() and not isinstance(error, BoardLimit):
                raise
            reason = str(error)
            break
        for row in page.data:
            if not matches(row):
                continue
            results.add(row)
            if results.first_scope_full():
                return SearchResults(results=results.results(), incomplete_reason=None)
        url = page.links.next
        if url is not None and not FEED.fullmatch(url):
            raise BoardError("Arbeitnow returned an unsupported next page. Try again later.")
    return SearchResults(results=results.results(), incomplete_reason=reason)


async def search_scopes(search: SearchRequest, scopes: list[Scope]) -> SearchResults:
    async with httpx.AsyncClient(trust_env=False, timeout=20) as client:
        async def read_page(url: str) -> Page:
            return await fetch_page(client, url)

        return await collect_scopes(search, read_page, scopes)
