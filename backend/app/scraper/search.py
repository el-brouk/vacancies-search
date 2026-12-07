"""Shared search preferences, listing data, and literal filter matching."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from time import time
from typing import Annotated, Literal

from bs4 import BeautifulSoup
from pydantic import BaseModel, ConfigDict, Field, StringConstraints


SiteId = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_-]{0,63}$")]


class ListingLinks(BaseModel):
    """Reviewed hosts and path segments. Braces identify variable segments."""

    hosts: tuple[str, ...]
    path: str

    def canonical(self, url: str) -> str:
        hosts = "|".join(re.escape(host) for host in self.hosts)
        tokens = {"{slug}": r"[\w-]+", "{slug-id}": r"[\w-]+-[0-9]+",
                  "{id}": r"[0-9]+", "{id-slug}": r"[0-9]+-[\w-]+"}
        path = "/".join(tokens.get(part, re.escape(part)) for part in self.path.split("/"))
        if not re.fullmatch(rf"https://(?:{hosts})(?::443)?{path}", url):
            raise ValueError("Unexpected listing destination")
        return url.replace(":443/", "/")


class Listing(BaseModel):
    site: SiteId
    title: str = Field(min_length=1)
    url: str
    company: str | None = Field(default=None, validation_alias="company_name")

    @property
    def board_identity(self) -> str:
        return f"{self.site}:{self.url}"


Keyword = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class SearchFilters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    period_days: Literal[1, 7, 14] | None = None
    remote_only: bool = False
    description_keywords: list[Keyword] = Field(default_factory=list)


class SearchRequest(SearchFilters):
    keyword: Keyword


class FilterableListing(Listing):
    created_at: int | None = None
    remote: bool | None = None
    description: str | None = None


def whole_board(row: FilterableListing) -> bool:
    return True


@dataclass(frozen=True)
class Scope:
    includes: Callable[[FilterableListing], bool] = whole_board
    browser_page: bool = True


class SearchResults(BaseModel):
    results: list[Listing]
    incomplete_reason: str | None


class OrderedMatches:
    """Keep up to 20 listings for each entry, in feed order, during a single feed scan."""

    def __init__(self, scopes: list[Scope]) -> None:
        self.scopes = scopes
        self.groups: list[dict[str, Listing]] = [{} for _ in scopes]

    def add(self, row: FilterableListing) -> None:
        for scope, group in zip(self.scopes, self.groups):
            if scope.includes(row):
                if len(group) < 20:
                    group.setdefault(row.board_identity, row)
                break

    def first_scope_full(self) -> bool:
        return len(self.groups[0]) == 20

    def results(self) -> list[Listing]:
        seen: set[str] = set()
        rows = []
        for group in self.groups:
            for row in group.values():
                if row.url not in seen:
                    seen.add(row.url)
                    rows.append(row)
                    if len(rows) == 20:
                        return rows
        return rows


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
