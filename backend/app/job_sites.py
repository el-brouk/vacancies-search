"""Resolve saved entries and keep collection restricted to registered board collectors."""

import hashlib
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal
from urllib.parse import quote, unquote, urlsplit

import idna
from pydantic import BaseModel, Field

from app.models import LocalAccount
from app.site_discovery import SiteCheck
from app.scraper import arbeitnow, habr, hirify, remotive
from app.scraper.search import ListingLinks, Scope, SearchFilters, SearchRequest, SearchResults, SiteId


class SavedSite(BaseModel):
    hostname: str
    path: str = "/"
    enabled: bool
    check: SiteCheck | None = None

    @property
    def url(self) -> str:
        return f"https://{self.hostname}{self.path}"

    @property
    def entry_id(self) -> str:
        if self.path == "/":
            return self.hostname
        return hashlib.sha256(self.url.encode()).hexdigest()


class SearchPreferences(SearchFilters):
    saved_sites: list[SavedSite] = Field(default_factory=list)


@dataclass
class SetupIssue:
    reason: str
    action: str


@dataclass
class Board:
    id: SiteId | None
    name: str
    method: str
    documentation: str
    search_path: str
    collector: Callable[[SearchRequest, list[Scope]], Awaitable[SearchResults]] | None
    check_setup: Callable[[LocalAccount], SetupIssue | None] | None = None
    manual_reason: str | None = None
    listing_links: ListingLinks | None = None
    aliases: tuple[str, ...] = ()
    page_scope: Callable[[str], Scope | None] | None = None
    normalize_query: Callable[[str, str], str | None] | None = None
    access_under_review: bool = False

    def scope(self, path: str) -> Scope | None:
        if path.rstrip("/") in {"", self.search_path.rstrip("/")}:
            return Scope()
        return self.page_scope(path) if self.page_scope else None


def hirify_setup(account: LocalAccount) -> SetupIssue | None:
    if reason := hirify.setup_reason():
        return SetupIssue(reason, hirify.SETUP)
    return None


BOARDS = {
    arbeitnow.HOST: Board("arbeitnow", "Arbeitnow", "Public jobs feed",
                          "https://www.arbeitnow.com/blog/job-board-api", "/jobs", arbeitnow.search_scopes,
                          listing_links=arbeitnow.LISTING, aliases=("arbeitnow.com",), page_scope=arbeitnow.employer_scope),
    remotive.HOST: Board("remotive", "Remotive", "Public jobs API",
                         "https://github.com/remotive-com/remote-jobs-api", "/remote-jobs", remotive.search_scopes,
                         listing_links=remotive.LISTING, aliases=("www.remotive.com",), page_scope=remotive.company_scope,
                         normalize_query=remotive.normalize_query),
    habr.HOST: Board("habr-career", "Habr Career", "Public vacancy RSS feed", "https://career.habr.com/vacancies",
                     "/vacancies", habr.search_scopes, listing_links=habr.LISTING),
    hirify.HOST: Board("hirify", "Hirify", "Hirify agent API", "https://hirify.me/mcp-api", "/",
                       hirify.search_scopes, check_setup=hirify_setup, listing_links=hirify.LISTING),
    "geekjob.ru": Board(None, "GeekJob", "Board search page", "https://geekjob.ru/vacancies",
                        "/vacancies", None, access_under_review=True),
    "app.rvc.global": Board(None, "RVC", "Board search page", "https://app.rvc.global/terms", "/jobs", None,
                            aliases=("rvc.global",),
                            manual_reason="RVC prohibits scraping, crawling and systematic downloads. Search directly on RVC."),
    "wellfound.com": Board(None, "Wellfound", "Board search page", "https://wellfound.com/terms", "/jobs", None,
                           manual_reason="Wellfound offers browser search. Its terms restrict collection of listings."),
}
LOCAL_SUFFIXES = {"arpa", "local", "localhost", "localdomain", "internal", "intranet", "lan", "home",
                  "corp", "test", "invalid", "example", "onion", "alt"}


def parse_site_entry(entry: str) -> tuple[str, str]:
    value = entry.strip()
    invalid = ValueError("Enter a public HTTPS site or page URL without credentials or a fragment.")
    if not value or any(c.isspace() or ord(c) < 32 or c in "\\#" for c in value):
        raise invalid
    try:
        url = urlsplit(value if "://" in value else "https://" + value)
        host = idna.encode((url.hostname or "").removesuffix("."), uts46=True, std3_rules=True).decode()
        port = url.port
    except (ValueError, idna.IDNAError):
        raise invalid from None
    suffix = host.rsplit(".", 1)[-1]
    if (url.scheme != "https" or url.username is not None or port not in (None, 443)
            or "[" in url.netloc or url.netloc.endswith(":") or "." not in host or suffix in LOCAL_SUFFIXES
            or not re.fullmatch(r"[a-z]{2,63}|xn--[a-z0-9-]+", suffix)):
        raise invalid
    path = url.path or "/"
    if "//" in path or re.search(r"%(?![0-9a-fA-F]{2})", path):
        raise invalid
    try:
        parts = [unquote(part, errors="strict") for part in path.split("/")]
    except UnicodeError:
        raise invalid from None
    if any(part in {".", ".."} or any(c in "/\\?#%" or ord(c) < 32 or ord(c) == 127 for c in part)
           for part in parts):
        raise invalid
    path = quote(path, safe="/%-._~!$&'()*+,;=:@")
    path = re.sub(r"%[0-9a-fA-F]{2}", lambda match: match.group().upper(), path)
    for canonical_host, board in BOARDS.items():
        if host in board.aliases and path.rstrip("/") in {"", board.search_path.rstrip("/")}:
            host = canonical_host
            break
    if "?" in value:
        board = BOARDS.get(host)
        query = board.normalize_query(path, url.query) if board and board.normalize_query else None
        if not query:
            raise ValueError("This page's query parameters are unsupported. Use a public page URL that preserves the intended scope.")
        path += "?" + query
    return host, path


SiteStatus = Literal["Ready to search", "Setup required", "Search manually", "Integration needed", "Search access needs review",
                     "Search method unverified", "Method discovered"]


class SiteDetails(BaseModel):
    entry_id: str
    url: str
    hostname: str
    enabled: bool
    checked_at: int | None = None
    site_id: SiteId | None
    name: str
    method: str
    status: SiteStatus
    reason: str
    action: str
    manual_url: str | None = None
    listing_links: ListingLinks | None = None


def describe_site(site: SavedSite, account: LocalAccount) -> SiteDetails:
    host = site.hostname
    board = BOARDS.get(host)
    details = SiteDetails(entry_id=site.entry_id, url=site.url, hostname=host, enabled=False, site_id=None,
                          name=board.name if board else host, method="Unknown", status="Search method unverified",
                          reason="This page has not been checked.", action="Save the URL again to check it.")
    if board is None:
        check = site.check
        if check:
            details.reason, details.checked_at = check.reason, check.checked_at
            if check.action:
                details.action = check.action
            if check.method:
                details.status, details.method = "Method discovered", check.method
                details.action = "The app can use this method once its access rules are confirmed and an integration is added."
            elif check.manual_path:
                details.status, details.method = "Search access needs review", "Board search page"
                details.reason = "The site publishes a vacancy search page."
                details.action = "In-app search needs a permitted way to read its listings and an integration for this site."
            if check.manual_path or check.public_destination:
                target = check.manual_path if site.path == "/" and check.manual_path else site.path
                details.manual_url = f"https://{host}{target}"
        return details
    details.method = board.method
    if board.manual_reason:
        details.status = "Search manually"
        details.reason = board.manual_reason
        details.manual_url = f"https://{host}{board.search_path}" if site.path == "/" else site.url
        details.action = "Open the search page in your browser."
    elif board.access_under_review:
        details.status = "Search access needs review"
        details.reason = "This site publishes a vacancy search page. Automated access has not been verified."
        details.action = "Open the search page in your browser."
        details.manual_url = f"https://{host}{board.search_path}" if site.path == "/" else site.url
    elif board.collector is None:
        details.status = "Integration needed"
        details.reason = f"{board.name} offers an official search method."
        details.action = "The app needs an integration with this site before it can return matching vacancies."
        details.manual_url = site.url
    elif (scope := board.scope(site.path)) is None:
        details.status = "Integration needed"
        details.reason = "The current integration cannot search within this saved page."
        details.action = "To search the whole board in the app, save its main jobs page."
        details.manual_url = site.url
    elif board.check_setup and (issue := board.check_setup(account)):
        details.status = "Setup required"
        details.reason, details.action = issue.reason, issue.action
        details.manual_url = site.url if scope.browser_page else None
    else:
        details.status, details.site_id, details.enabled = "Ready to search", board.id, site.enabled
        details.listing_links = board.listing_links
        details.manual_url = site.url if scope.browser_page else None
        details.reason = "The collector is available for this saved page."
        details.action = "Enter a title keyword and search." if site.enabled else "Enable this site to search."
    return details
