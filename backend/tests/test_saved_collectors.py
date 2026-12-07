"""Saved-board adapters use the signed-in, scoped search flow and original listing links."""

from dataclasses import replace

import pytest
from pydantic import SecretStr

from app.config import get_settings
from app.job_sites import BOARDS
from app.scraper import habr, hirify
from app.scraper.network import BoardAccessDenied
from app.scraper.search import Listing, ListingLinks, SearchResults


@pytest.mark.asyncio
async def test_register_board_and_search_saved_entry(client, monkeypatch):
    calls = []
    links = ListingLinks(hosts=("listings.fixture.org",), path="/jobs/{id}")
    row = Listing(site="fixture-site", title="C++ developer", url="https://listings.fixture.org/jobs/42")

    async def collect(request, scopes):
        calls.append(request.keyword)
        return SearchResults(results=[row], incomplete_reason=None)

    board = replace(BOARDS[habr.HOST], id="fixture-site", name="Fixture", listing_links=links, collector=collect)
    monkeypatch.setitem(BOARDS, "fixture.org", board)
    entry, = (await client.post("/api/my-sites", json={"entry": "fixture.org/vacancies"})).json()
    assert entry["listing_links"] == links.model_dump(mode="json")
    endpoint = f"/api/search?site=fixture-site&entry_id={entry['entry_id']}"
    payload = {"keyword": " C++ "}
    for _ in range(2):
        result = await client.post(endpoint, json=payload)
        assert result.json()["results"][0]["url"] == row.url
    assert len((await client.get("/api/vacancies")).json()) == 1
    row.url = "https://listings.fixture.org/private/42"
    assert (await client.post(endpoint, json=payload)).status_code == 502
    await client.patch("/api/my-sites/" + entry["entry_id"], json={"enabled": False})
    assert (await client.post(endpoint, json=payload)).status_code == 422
    assert calls == ["C++"] * 3


@pytest.mark.asyncio
async def test_habr_feed_search_and_invalid_channel(client, monkeypatch):
    data = b""
    async def fetch(connection, url, pattern, host, name):
        assert pattern.fullmatch(url) and url.endswith("&q=C%2B%2B")
        return data
    monkeypatch.setattr(habr, "fetch_feed", fetch)
    await client.post("/api/my-sites", json={"entry": habr.HOST + "/vacancies"})
    endpoint = "/api/search?site=habr-career"
    payload = {"keyword": "C++", "remote_only": True, "description_keywords": ["tooling"]}
    channel = '<rss><channel><link>https://career.habr.com/vacancies/rss</link>{}</channel></rss>'
    item = ('<item><title>Требуется «C++ Engineer» (Москва)</title><author>Example</author>'
            '<link>https://career.habr.com/vacancies/10</link><guid>10</guid>'
            '<description>Build tooling. Можно удалённо.</description>'
            '<pubDate>Mon, 7 Dec 2026 10:00:00 GMT</pubDate></item>')
    data = channel.format(item + item).encode()
    result = (await client.post(endpoint, json=payload)).json()
    assert [(r["title"], r["company"]) for r in result["results"]] == [("C++ Engineer", "Example")]
    data = channel.format("").encode()
    assert (await client.post(endpoint, json=payload)).json() == {"results": [], "incomplete_reason": None}
    for data in [b"<html>login</html>", channel.format(item.replace("/vacancies/10", "/profile/10")).encode()]:
        assert (await client.post(endpoint, json=payload)).status_code == 502


@pytest.mark.asyncio
async def test_hirify_key_scope_pagination_and_revocation(client, monkeypatch):
    import json
    settings = get_settings()
    monkeypatch.setattr(settings, "hirify_api_key", None)
    monkeypatch.setattr(hirify, "_access_denied", False)
    entry, = (await client.post("/api/my-sites", json={"entry": hirify.HOST})).json()
    assert entry["status"] == "Setup required"
    key = "test-personal-key"
    monkeypatch.setattr(settings, "hirify_api_key", SecretStr(key))
    site, = (await client.patch("/api/my-sites/" + entry["entry_id"], json={"enabled": True})).json()
    assert site["site_id"] == "hirify" and key not in str(site)
    calls = []
    async def fetch(connection, url, pattern, host, name):
        assert connection.headers["Authorization"] == f"Bearer {key}"
        assert host == "api.hirify.me" and pattern.fullmatch(url)
        assert "?search=C%2B%2B&params=title" in url
        number = int(url.split("=")[-1])
        calls.append(number)
        ids = [1, 2] if number == 1 else [2, 3]
        rows = [dict(vacancy_id=i, title="C++ Engineer", slug=f"{i}-engineer",
                     work_format=["remote"] if i != 1 else ["office"]) for i in ids]
        return json.dumps(dict(ok=True, data=rows, meta=dict(page=number, last_page=2))).encode()
    monkeypatch.setattr(hirify, "fetch_feed", fetch)
    payload = {"keyword": " C++ ", "remote_only": True}
    endpoint = "/api/search?site=hirify"
    result = (await client.post(endpoint, json=payload)).json()
    assert [r["url"] for r in result["results"]] == ["https://hirify.me/jobs/2-engineer", "https://hirify.me/jobs/3-engineer"]
    assert calls == [1, 2]
    assert (await client.post(endpoint, json={**payload, "period_days": 1})).json()["incomplete_reason"]
    assert calls == [1, 2]

    async def denied(*args):
        raise BoardAccessDenied("Access denied")
    monkeypatch.setattr(hirify, "fetch_feed", denied)
    response = await client.post(endpoint, json=payload)
    assert response.status_code == 502 and key not in response.text
    assert (await client.get("/api/my-sites")).json()[0]["status"] == "Setup required"
