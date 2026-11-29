"""Read the Arbeitnow list feed. Only the API host receives network requests."""

import re
from collections.abc import Awaitable, Callable
from typing import Literal

import httpx
from pydantic import BaseModel, ValidationError, field_validator

from app.scraper.network import BoardError, BoardLimit, fetch_feed

from app.scraper.search import FilterableListing, Listing, SearchRequest, SearchResults, listing_matcher

HOST = "www.arbeitnow.com"
FIRST = f"https://{HOST}/api/job-board-api?page=1"
FEED = re.compile(r"https://www\.arbeitnow\.com(?::443)?/api/job-board-api\?page=[1-9][0-9]*")
LISTING = re.compile(
    r"https://www\.arbeitnow\.(?:com|co\.uk|fr|ch|nl)(?::443)?"
    r"/jobs/companies/[\w-]+/[\w-]+"
)


class FeedListing(FilterableListing):
    site: Literal["arbeitnow"] = "arbeitnow"

    @field_validator("url")
    @classmethod
    def canonical_url(cls, value: str) -> str:
        if not LISTING.fullmatch(value):
            raise ValueError("Unexpected listing destination")
        return value.replace(":443/", "/")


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
    matches = listing_matcher(search)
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
        except BoardError as error:
            if not results and not isinstance(error, BoardLimit):
                raise
            reason = str(error)
            break
        for row in page.data:
            if row.url in results or not matches(row):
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
