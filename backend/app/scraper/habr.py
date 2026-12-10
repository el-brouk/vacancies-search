"""Read the keyword-scoped RSS snapshot advertised by Habr Career's vacancies page."""

import re
from email.utils import parsedate_to_datetime
from urllib.parse import quote

import httpx
from lxml import etree

from app.scraper.network import BoardError, fetch_feed
from app.scraper.search import FilterableListing, ListingLinks, OrderedMatches, Scope, SearchRequest, SearchResults, listing_matcher

HOST = "career.habr.com"
LISTING = ListingLinks(hosts=(HOST,), path="/vacancies/{id}")
FEED = re.compile(r"https://career\.habr\.com/vacancies/rss\?page=1&per_page=25&q=(?:[A-Za-z0-9._~-]|%[0-9A-F]{2})+")


def read_snapshot(data: bytes) -> list[FilterableListing]:
    try:
        root = etree.fromstring(data, parser=etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True))
        channel = root.find("channel")
        if (root.tag != "rss" or root.getroottree().docinfo.doctype or channel is None
                or channel.findtext("link") != f"https://{HOST}/vacancies/rss"):
            raise ValueError("Unexpected RSS channel")
        rows = []
        for item in channel.findall("item"):
            url = LISTING.canonical(item.findtext("link") or "")
            if url.rsplit("/", 1)[1] != item.findtext("guid"):
                raise ValueError("Unexpected listing identity")
            title = re.fullmatch(r"Требуется «(.+)»(?: \(.*\))?", item.findtext("title") or "")
            if not title:
                raise ValueError("Unexpected RSS title")
            description = item.findtext("description")
            published = item.findtext("pubDate")
            rows.append(FilterableListing(site="habr-career", url=url, title=title[1],
                        company_name=item.findtext("author"), description=description,
                        remote="Можно удалённо." in (description or "").split(". ", 1)[-1],
                        created_at=int(parsedate_to_datetime(published).timestamp()) if published else None))
        return rows
    except (etree.XMLSyntaxError, ValueError, OverflowError) as error:
        raise BoardError("Habr Career returned an unexpected vacancy feed. Try again later.") from error


async def search_scopes(search: SearchRequest, scopes: list[Scope]) -> SearchResults:
    url = f"https://{HOST}/vacancies/rss?page=1&per_page=25&q={quote(search.keyword, safe='')}"
    async with httpx.AsyncClient(trust_env=False, timeout=20) as client:
        rows = read_snapshot(await fetch_feed(client, url, FEED, HOST, "Habr Career"))
    matches = listing_matcher(search)
    results = OrderedMatches(scopes)
    for row in rows:
        if matches(row):
            results.add(row)
        if results.first_scope_full():
            break
    reason = None
    if len(rows) >= 50 and not results.first_scope_full():
        reason = "Habr Career's RSS feed covers the latest 50 items for this search."
    return SearchResults(results=results.results(), incomplete_reason=reason)
