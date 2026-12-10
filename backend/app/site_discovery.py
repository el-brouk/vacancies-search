"""Read a submitted public page for published job-search methods."""

import asyncio
import re
from math import ceil
from time import time
from typing import Literal
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup, ParserRejectedMarkup
from protego import Protego
from pydantic import BaseModel, Field

from app.scraper.network import BoardError, UnsafeDestination, pinned_urls, retry_delay

USER_AGENT = "VacanciesSearch"
MIB = 1024 * 1024
HTML_MAX_BYTES = 4 * MIB
ROBOTS_MAX_BYTES = MIB
JOB_PAGE = re.compile(r"(?:find|browse|search|view all)\s+(?:open\s+)?(?:jobs|roles|vacancies)|"
                      r"^(?:jobs|open positions|job search|job openings|вакансии|поиск вакансий|найти работу)$", re.I)


class SiteCheck(BaseModel):
    checked_at: int = Field(default_factory=lambda: int(time()))
    method: Literal["RSS job feed", "Atom job feed", "Jobs API documentation"] | None = None
    public_destination: bool = False
    retry_at: int | None = None
    manual_path: str | None = None
    reason: str
    action: str | None = None


def same_host_path(base_url: str, href: str, host: str) -> str | None:
    if not href or any(c in href for c in "\\?#") or any(ord(c) < 32 for c in href):
        return None
    try:
        url = urlsplit(urljoin(base_url, href))
    except ValueError:
        return None
    if url.scheme != "https" or url.netloc.lower() not in {host, host + ":443"}:
        return None
    path = url.path or "/"
    if path != "/" and not re.fullmatch(r"(?:/[\w.-]+)+/?", path):
        return None
    return path


def published_methods(html: bytes, host: str, requested_path: str) -> SiteCheck:
    page = BeautifulSoup(html, "html.parser")
    if page.select_one('input[type="password"]'):
        return SiteCheck(public_destination=True, reason="This page requires a board login.")
    if page.select_one('.g-recaptcha, .h-captcha, .cf-turnstile, iframe[src*="recaptcha"], iframe[src*="hcaptcha"]'):
        return SiteCheck(public_destination=True, reason="This page requests verification.")
    origin = f"https://{host}{requested_path or '/'}"
    base = page.find("base", href=True)
    try:
        base_url = urljoin(origin, str(base["href"])) if base else origin
    except ValueError:
        return SiteCheck(public_destination=True, reason="The page supplied an invalid base URL.")
    method = None
    paths: dict[str, str] = {}
    for tag in page.find_all(["a", "link"], href=True):
        path = same_host_path(base_url, str(tag["href"]).strip(), host)
        if path is None:
            continue
        label = tag.get_text(" ", strip=True) or str(tag.get("title") or tag.get("aria-label") or "")
        if tag.name == "link" and "alternate" in tag.get("rel", []) and re.search(r"\b(jobs?|vacancies)\b", label, re.I):
            feed = {"application/rss+xml": "RSS job feed", "application/atom+xml": "Atom job feed"}.get(tag.get("type"))
            if feed:
                method = feed
        elif tag.name == "a":
            if re.fullmatch(r"(?:public |official )?(?:jobs?|vacancies) api(?: documentation| docs)?", label, re.I):
                method = "Jobs API documentation"
            elif JOB_PAGE.search(label):
                paths[path.rstrip("/")] = path
    manual = paths.get(requested_path) or next(iter(paths.values()), None)
    if method:
        reason = "The page advertises this method. Its automated access terms still need review."
    elif manual:
        reason = "The site publishes a vacancy search page."
    else:
        reason = "The page did not identify a job search page, jobs API, or job feed."
    return SiteCheck(public_destination=True, method=method, manual_path=manual, reason=reason)


class PageUnavailable(BoardError):
    """The public server responded but the discovery request could not proceed."""


class PageTooLarge(BoardError):
    def __init__(self, path: str, limit: int) -> None:
        resource = "robots.txt" if path == "/robots.txt" else "The HTML page"
        super().__init__(f"{resource} exceeds the {limit // MIB} MiB site check limit.")
        self.action = ("The app needs the site's access rules before it can check its pages."
                       if path == "/robots.txt" else "Try saving a smaller vacancy search page on this site.")


class PageRedirect(BoardError):
    def __init__(self, path: str) -> None:
        super().__init__("The site redirected this check.")
        self.path = path


async def read_public_page(client: httpx.AsyncClient, host: str, path: str) -> bytes:
    url = f"https://{host}{path}"
    addresses = await pinned_urls(url, re.compile(re.escape(url)), host, "This site")
    for attempt in range(2):
        try:
            address = addresses[attempt % len(addresses)]
            headers = {"Host": host, "Accept-Encoding": "identity", "User-Agent": USER_AGENT}
            async with client.stream("GET", address, headers=headers, extensions={"sni_hostname": host}) as response:
                if path == "/robots.txt" and response.status_code in {404, 410}:
                    return b""
                if response.status_code in {401, 403}:
                    raise PageUnavailable(f"The board restricted the site check (HTTP {response.status_code}).")
                if response.status_code == 429 or "retry-after" in response.headers and response.is_error:
                    error = PageUnavailable(f"The board asked to retry later (HTTP {response.status_code}).")
                    error.retry_after = retry_delay(response.headers.get("retry-after"))
                    raise error
                if response.is_redirect and path != "/robots.txt":
                    destination = same_host_path(url, response.headers.get("location", ""), host)
                    if destination is not None:
                        raise PageRedirect(destination)
                if response.status_code != 200:
                    reason = "Use the site's final HTTPS hostname." if response.is_redirect else "Save again to retry."
                    raise BoardError(f"The site check received HTTP {response.status_code}. {reason}")
                if path == "/robots.txt" and response.headers.get("content-type", "").startswith("text/html"):
                    raise PageUnavailable("The board returned a webpage for its robots rules.")
                if path != "/robots.txt" and response.headers.get("content-type", "").split(";")[0].strip().lower() not in {
                    "text/html", "application/xhtml+xml"
                }:
                    raise BoardError("The page did not return HTML.")
                if response.headers.get("content-encoding", "identity").lower() != "identity":
                    raise BoardError("The site did not provide an uncompressed page for this check.")
                limit = ROBOTS_MAX_BYTES if path == "/robots.txt" else HTML_MAX_BYTES
                body = bytearray()
                async for chunk in response.aiter_raw():
                    if len(body) + len(chunk) > limit:
                        raise PageTooLarge(path, limit)
                    body.extend(chunk)
                return bytes(body)
        except (httpx.TransportError, OSError):
            if attempt:
                raise
            await asyncio.sleep(0.3)
    raise BoardError("The site could not be reached.")


async def check_site(host: str, requested_path: str) -> SiteCheck:
    path = requested_path or "/"
    try:
        async with asyncio.timeout(18), httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=5) as client:
            rules = await read_public_page(client, host, "/robots.txt")
            robots = await asyncio.to_thread(Protego.parse, rules.decode("utf-8-sig", errors="replace"))
            if robots.crawl_delay(USER_AGENT) or robots.request_rate(USER_AGENT) or robots.visit_time(USER_AGENT):
                return SiteCheck(public_destination=True, reason="The site specifies a crawl interval. Its search method needs review.")
            visited: set[str] = set()
            while path not in visited and len(visited) < 4:
                if not robots.can_fetch(f"https://{host}{path}", USER_AGENT):
                    return SiteCheck(public_destination=True, reason="The site's robots rules disallow checking this page.")
                visited.add(path)
                try:
                    html = await read_public_page(client, host, path)
                except PageRedirect as redirect:
                    path = redirect.path
                    continue
                return await asyncio.to_thread(published_methods, html, host, path)
            return SiteCheck(reason="The page redirected repeatedly. Save its final public HTTPS URL.")
    except PageTooLarge as error:
        return SiteCheck(reason=str(error), action=error.action)
    except PageUnavailable as error:
        retry_at = ceil(time() + min(error.retry_after, 2**52)) if error.retry_after else None
        return SiteCheck(public_destination=True, reason=str(error), retry_at=retry_at)
    except ParserRejectedMarkup:
        return SiteCheck(reason="The page could not be read as HTML.")
    except UnsafeDestination:
        raise
    except BoardError as error:
        return SiteCheck(reason=str(error))
    except (TimeoutError, httpx.TransportError, OSError):
        return SiteCheck(reason="The site did not respond successfully to the HTTPS check. Save again to retry.")
