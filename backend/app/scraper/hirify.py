"""Interactive personal searches using the read-only Hirify Agent API endpoint."""

import re
from time import monotonic
from typing import Literal
from urllib.parse import quote

import httpx
from pydantic import BaseModel, Field

from app.config import get_settings
from app.scraper.network import BoardError, BoardAccessDenied, BoardLimit, fetch_feed
from app.scraper.search import FilterableListing, ListingLinks, OrderedMatches, Scope, SearchRequest, SearchResults, listing_matcher

HOST = "hirify.me"
API_HOST = "api.hirify.me"
LISTING = ListingLinks(hosts=(HOST,), path="/jobs/{id-slug}")
FEED = re.compile(r"https://api\.hirify\.me/api/agent/vacancies\?search="
                  r"(?:[A-Za-z0-9._~-]|%[0-9A-F]{2})+&params=title&per_page=50&page=[1-9][0-9]*")
MAX_PAGES = 4
_retry_at = 0.0
_access_denied = False
SETUP = "Set VACANCIES_HIRIFY_API_KEY to your personal Hirify Plus agent key in the local environment or .env, then restart the API."


def setup_reason() -> str | None:
    if _access_denied:
        return "Hirify denied access. Check the key’s read permission and Plus access."
    if not get_settings().hirify_api_key:
        return "Hirify requires a personal agent key."
    return None


class Card(BaseModel):
    vacancy_id: int = Field(gt=0)
    slug: str
    title: str
    work_format: list[str]
    company: str | None = None

    def listing(self) -> FilterableListing:
        url = LISTING.canonical(f"https://{HOST}/jobs/{self.slug}")
        if not self.slug.startswith(f"{self.vacancy_id}-"):
            raise ValueError("Unexpected Hirify vacancy ID")
        return HirifyListing(site="hirify", vacancy_id=self.vacancy_id, title=self.title, url=url,
                             remote="remote" in [value.casefold() for value in self.work_format],
                             company_name=self.company)


class HirifyListing(FilterableListing):
    vacancy_id: int

    @property
    def board_identity(self) -> str:
        return f"{self.site}:{self.vacancy_id}"


class Pagination(BaseModel):
    page: int = Field(ge=1)
    last_page: int = Field(ge=1)


class Page(BaseModel):
    ok: Literal[True]
    data: list[Card]
    meta: Pagination


async def search_scopes(search: SearchRequest, scopes: list[Scope]) -> SearchResults:
    global _retry_at, _access_denied
    key = get_settings().hirify_api_key
    if not key:
        raise BoardError(SETUP)
    if search.period_days or search.description_keywords:
        return SearchResults(results=[], incomplete_reason="Hirify search cards omit posting dates and descriptions. "
                             "Clear Posted and Description keywords to search this site.")
    if monotonic() < _retry_at:
        raise BoardLimit("Hirify requested a pause. Try again after its retry interval.")
    results = OrderedMatches(scopes)
    matches = listing_matcher(search)
    query = quote(search.keyword, safe="")
    reason = None
    async with httpx.AsyncClient(trust_env=False, timeout=20,
                                 headers={"Authorization": f"Bearer {key.get_secret_value()}"}) as client:
        for number in range(1, MAX_PAGES + 1):
            url = f"https://{API_HOST}/api/agent/vacancies?search={query}&params=title&per_page=50&page={number}"
            try:
                data = await fetch_feed(client, url, FEED, API_HOST, "Hirify")
                page = Page.model_validate_json(data)
                if page.meta.page != number or (not page.data and number < page.meta.last_page):
                    raise ValueError("Unexpected pagination")
                for card in page.data:
                    row = card.listing()
                    if matches(row):
                        results.add(row)
                    if results.first_scope_full():
                        break
            except ValueError as error:
                reason = "Hirify returned an unexpected search response. Check the API version."
                if not results.results():
                    raise BoardError(reason) from error
                break
            except BoardError as error:
                if isinstance(error, BoardAccessDenied):
                    _access_denied = True
                    raise BoardError(f"Hirify denied access. {SETUP}") from error
                if isinstance(error, BoardLimit) or error.retry_after:
                    _retry_at = monotonic() + max(error.retry_after, 60)
                if not results.results():
                    raise
                reason = str(error)
                break
            if results.first_scope_full() or number >= page.meta.last_page:
                break
        else:
            reason = "Hirify reached the per-search page limit. Narrow the keyword to search again."
    return SearchResults(results=results.results(), incomplete_reason=reason)
