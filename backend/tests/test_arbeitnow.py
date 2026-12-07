import httpx
import pytest

from app.job_sites import BOARDS
from app.scraper.network import pinned_urls
from app.scraper import arbeitnow as board


@pytest.mark.asyncio
@pytest.mark.parametrize("status,location", [(200, None), (302, "https://example.net"), (403, None)])
async def test_feed_response(monkeypatch, status, location):
    async def resolve(*args, **kwargs):
        return [(2, 1, 6, "", ("8.8.8.8", 443))]

    import asyncio
    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolve)

    def serve(request):
        assert request.url.host == "8.8.8.8"
        assert request.headers["host"] == request.extensions["sni_hostname"] == board.HOST
        return httpx.Response(status, headers={"location": location} if location else {},
                              json={"data": [], "links": {"next": None}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        if status == 200:
            assert (await board.fetch_page(client, board.FIRST)).data == []
        else:
            with pytest.raises(board.BoardError):
                await board.fetch_page(client, board.FIRST)


def row(i, title):
    return {"title": title, "url": f"https://{board.HOST}/jobs/companies/example/job-{i}",
            "company_name": "Example"}


@pytest.mark.asyncio
async def test_multipage_order_and_cutoff():
    calls = []
    async def read(url):
        calls.append(url)
        number = len(calls)
        assert number <= 2
        data = [row(99, "Other"), row(1, "Vue.js"), row(1, "Vue.js")] if number == 1 else [
            row(i, "VUE.js") for i in range(1, 24)]
        return board.Page.model_validate({"data": data, "links": {"next": board.FIRST[:-1] + str(number + 1)}})

    found = await board.collect(board.SearchRequest(keyword="  vUe. "), read)
    assert [r.url for r in found.results] == [row(i, "")["url"] for i in range(1, 21)]
    assert found.incomplete_reason is None


@pytest.mark.asyncio
async def test_search_api(client, monkeypatch):
    async def read(url):
        assert url == board.FIRST
        return board.Page.model_validate({"data": [row(1, "Vue"), row(2, "Python"), row(3, "Vue 3")],
                                          "links": {"next": None}})

    async def search(keyword, scopes):
        return await board.collect(keyword, read)

    assert (await client.post("/api/my-sites", json={"entry": board.HOST})).status_code == 200
    monkeypatch.setattr(BOARDS[board.HOST], "collector", search)
    for keyword, expected in [(" Vue ", ["Vue", "Vue 3"]), ("python", ["Python"]), ("vue", ["Vue", "Vue 3"])]:
        response = await client.post("/api/search", json={"keyword": keyword})
        assert response.status_code == 200
        assert [r["title"] for r in response.json()["results"]] == expected
        assert all(r["company"] == "Example" for r in response.json()["results"])
    assert len((await client.get("/api/vacancies")).json()) == 3
    assert (await client.post("/api/search", json={"keyword": " "})).status_code == 422


@pytest.mark.asyncio
@pytest.mark.parametrize("limited", [True, False])
async def test_partial_search_retains_matches(limited: bool) -> None:
    async def read(url: str) -> board.Page:
        if url != board.FIRST:
            raise board.BoardLimit("Request limit reached.")
        return board.Page.model_validate({
            "data": [row(1, "Vue")],
            "links": {"next": board.FIRST[:-1] + "2" if limited else board.FIRST},
        })

    found = await board.collect(board.SearchRequest(keyword="vue"), read)
    assert [r.title for r in found.results] == ["Vue"]
    assert found.incomplete_reason


@pytest.mark.asyncio
async def test_mixed_dns_answers_are_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    async def resolve(*args, **kwargs):
        return [(2, 1, 6, "", (ip, 443)) for ip in ["8.8.8.8", "127.0.0.1"]]

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolve)
    with pytest.raises(board.BoardError, match="unsafe destination"):
        await pinned_urls(board.FIRST, board.FEED, board.HOST, "Arbeitnow")


@pytest.mark.asyncio
async def test_combined_filters_before_cutoff_and_reset(client, monkeypatch):
    now = 1_800_000_000
    monkeypatch.setattr("app.scraper.search.time", lambda: now)
    day = 86400
    data = [row(i, "Vue") for i in range(20)]
    for i, (age, remote, description, title) in enumerate([
        (day, True, "Build <b>TypeScript</b> tools in ENGLISH", "Vue"),
        (7 * day, True, "English &amp; TypeScript", "Vue"),
        (14 * day, True, "TypeScript and English", "Vue"),
        (14 * day + 1, True, "English TypeScript", "Vue"),
        (1, False, "English TypeScript", "Vue"),
        (1, True, "English", "Vue TypeScript"),
        (1, True, '<a title="English">TypeScript</a>', "Vue"),
        (1, True, "English TypeScript Vue", "React"),
    ], start=20):
        data.append({**row(i, title), "created_at": now - age, "remote": remote,
                     "description": description})

    async def read(url: str) -> board.Page:
        return board.Page.model_validate({"data": data, "links": {"next": None}})

    async def search(request: board.SearchRequest, scopes) -> board.SearchResults:
        return await board.collect(request, read)

    assert (await client.post("/api/my-sites", json={"entry": board.HOST})).status_code == 200
    monkeypatch.setattr(BOARDS[board.HOST], "collector", search)
    for days, ids in [(1, [20]), (7, [20, 21]), (14, [20, 21, 22]), (None, [20, 21, 22, 23])]:
        response = await client.post("/api/search", json={
            "keyword": "vue", "period_days": days, "remote_only": True,
            "description_keywords": ["typesCript", " English "],
        })
        assert response.status_code == 200
        assert [r["url"] for r in response.json()["results"]] == [row(i, "")["url"] for i in ids]

    cleared = await client.post("/api/search", json={"keyword": "vue", "period_days": None,
                                "remote_only": False, "description_keywords": []})
    original = await client.post("/api/search", json={"keyword": "vue"})
    assert cleared.json() == original.json()
    assert [r["url"] for r in cleared.json()["results"]] == [row(i, "")["url"] for i in range(20)]
