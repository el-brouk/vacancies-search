"""Search Remotive's single-page remote-only feed, refreshed at most every six hours."""

import asyncio
import re
from urllib.parse import parse_qsl, urlencode, urlsplit
from datetime import datetime, timezone
from time import monotonic
from typing import Literal

import httpx
from pydantic import BaseModel, ValidationError, field_validator, model_validator

from app.scraper.network import BoardError, fetch_feed
from app.scraper.search import FilterableListing, ListingLinks, OrderedMatches, Scope, SearchRequest, SearchResults, listing_matcher

HOST = "remotive.com"
FEED_URL = "https://remotive.com/api/remote-jobs"
FEED = re.compile(r"https://remotive\.com(?::443)?/api/remote-jobs")
LISTING = ListingLinks(hosts=(HOST,), path="/remote-jobs/{slug}/{slug-id}")


class RemoteJob(FilterableListing):
    site: Literal["remotive"] = "remotive"
    remote: Literal[True] = True
    id: int
    publication_date: datetime | None = None

    @property
    def board_identity(self) -> str:
        return f"{self.site}:{self.id}"

    @field_validator("url")
    @classmethod
    def canonical_url(cls, url: str) -> str:
        return LISTING.canonical(url)

    @model_validator(mode="after")
    def normalize_job(self) -> "RemoteJob":
        if not self.url.endswith(f"-{self.id}"):
            raise ValueError("Remotive listing ID mismatch")
        if self.publication_date:
            date = self.publication_date
            self.created_at = int((date if date.tzinfo else date.replace(tzinfo=timezone.utc)).timestamp())
        return self


class Feed(BaseModel):
    jobs: list[RemoteJob]


FEED_LIFETIME = 6 * 3600
FAILURE_COOLDOWN = 60
_cache: Feed | str | None = None
_refresh_at = 0.0
_lock = asyncio.Lock()


async def fetch_jobs() -> Feed:
    async with httpx.AsyncClient(trust_env=False, timeout=20) as client:
        data = await fetch_feed(client, FEED_URL, FEED, HOST, "Remotive")
    try:
        return Feed.model_validate_json(data)
    except ValidationError:
        raise BoardError("Remotive returned an unexpected feed. Try again later.") from None


async def read_feed() -> Feed:
    global _cache, _refresh_at
    async with _lock:
        if _cache is not None and monotonic() < _refresh_at:
            if isinstance(_cache, str):
                raise BoardError(_cache)
            return _cache
        try:
            _cache = await fetch_jobs()
        except BoardError as error:
            _cache = str(error)
            _refresh_at = monotonic() + max(FAILURE_COOLDOWN, error.retry_after)
            raise
        _refresh_at = monotonic() + FEED_LIFETIME
        return _cache


def normalize_query(path: str, query: str) -> str | None:
    pairs = parse_qsl(query, keep_blank_values=True)
    if (path == "/api/remote-jobs" and len(pairs) == 1 and "&" not in query
            and pairs[0][0] == "company_name" and re.fullmatch(r"[\w .&'()-]{1,120}", pairs[0][1])
            and pairs[0][1].strip()):
        return urlencode(pairs)
    return None


def company_scope(path: str) -> Scope | None:
    url = urlsplit(path)
    if url.path.rstrip("/") != "/api/remote-jobs":
        return None
    if not url.query:
        return Scope(browser_page=False)
    if normalize_query(url.path, url.query) is None:
        return None
    company = parse_qsl(url.query)[0][1].casefold()
    return Scope(lambda row: company in (row.company or "").casefold(), browser_page=False)


async def search_scopes(search: SearchRequest, scopes: list[Scope]) -> SearchResults:
    matches = listing_matcher(search)
    results = OrderedMatches(scopes)
    for job in (await read_feed()).jobs:
        if matches(job):
            results.add(job)
            if results.first_scope_full():
                break
    return SearchResults(results=results.results(), incomplete_reason=None)
