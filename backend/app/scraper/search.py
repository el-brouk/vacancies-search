"""Shared search preferences, listing data, and literal filter matching."""

from collections.abc import Callable
from time import time
from typing import Annotated, Literal

from bs4 import BeautifulSoup
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator


SiteId = Literal["arbeitnow", "remotive"]
SITES: dict[SiteId, str] = {"arbeitnow": "Arbeitnow", "remotive": "Remotive"}


class Listing(BaseModel):
    site: SiteId
    title: str = Field(min_length=1)
    url: str
    company: str | None = Field(default=None, validation_alias="company_name")

    @property
    def board_identity(self) -> str:
        return f"{self.site}:{self.url}"


Keyword = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class SearchPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    period_days: Literal[1, 7, 14] | None = None
    remote_only: bool = False
    description_keywords: list[Keyword] = Field(default_factory=list)

    site_ids: list[SiteId] = Field(default_factory=lambda: ["arbeitnow"], min_length=1)

    @field_validator("site_ids")
    @classmethod
    def distinct_sites(cls, sites: list[SiteId]) -> list[SiteId]:
        if len(set(sites)) != len(sites):
            raise ValueError("Select each site once")
        return sites


class SearchRequest(SearchPreferences):
    keyword: Keyword


class FilterableListing(Listing):
    created_at: int | None = None
    remote: bool | None = None
    description: str | None = None


class SearchResults(BaseModel):
    results: list[Listing]
    incomplete_reason: str | None


def listing_matcher(search: SearchRequest) -> Callable[[FilterableListing], bool]:
    title_keyword = search.keyword.casefold()
    description_terms = [term.casefold() for term in search.description_keywords]
    now = int(time())
    earliest = now - search.period_days * 86400 if search.period_days else None

    def matches(row: FilterableListing) -> bool:
        if title_keyword not in row.title.casefold():
            return False
        if search.remote_only and row.remote is not True:
            return False
        if earliest is not None and (row.created_at is None or not earliest <= row.created_at <= now):
            return False
        if description_terms:
            text = BeautifulSoup(row.description or "", "html.parser").get_text(" ", strip=True)
            description = " ".join(text.split()).casefold()
            if not all(term in description for term in description_terms):
                return False
        return True

    return matches
