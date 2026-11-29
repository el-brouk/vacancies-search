"""Search Remotive's single-page remote-only feed, refreshed at most every six hours."""

import asyncio
import re
from datetime import datetime, timezone
from time import monotonic
from typing import Literal

import httpx
from pydantic import BaseModel, ValidationError, field_validator, model_validator

from app.scraper.network import BoardError, fetch_feed
from app.scraper.search import FilterableListing, Listing, SearchRequest, SearchResults, listing_matcher

HOST = "remotive.com"
FEED_URL = "https://remotive.com/api/remote-jobs"
FEED = re.compile(r"https://remotive\.com(?::443)?/api/remote-jobs")
LISTING = re.compile(r"https://remotive\.com(?::443)?/remote-jobs/[\w-]+/[\w-]+-([0-9]+)")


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
        if not LISTING.fullmatch(url):
            raise ValueError("Unexpected Remotive listing destination")
        return url.replace(":443/", "/")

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


async def search_board(search: SearchRequest) -> SearchResults:
    matches = listing_matcher(search)
    results: dict[int, Listing] = {}
    for job in (await read_feed()).jobs:
        if job.id not in results and matches(job):
            results[job.id] = job
            if len(results) == 20:
                break
    return SearchResults(results=list(results.values()), incomplete_reason=None)
