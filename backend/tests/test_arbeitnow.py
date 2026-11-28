import httpx
import pytest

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

    found = await board.collect("  vUe. ", read)
    assert [r.url for r in found.results] == [row(i, "")["url"] for i in range(1, 21)]
    assert found.incomplete_reason is None


@pytest.mark.asyncio
async def test_search_api(client, monkeypatch):
    async def read(url):
        assert url == board.FIRST
        return board.Page.model_validate({"data": [row(1, "Vue"), row(2, "Python"), row(3, "Vue 3")],
                                          "links": {"next": None}})

    async def search(keyword):
        return await board.collect(keyword, read)

    monkeypatch.setattr("app.api.search.search_board", search)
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

    found = await board.collect("vue", read)
    assert [r.title for r in found.results] == ["Vue"]
    assert found.incomplete_reason


@pytest.mark.asyncio
async def test_mixed_dns_answers_are_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    async def resolve(*args, **kwargs):
        return [(2, 1, 6, "", (ip, 443)) for ip in ["8.8.8.8", "127.0.0.1"]]

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolve)
    with pytest.raises(board.BoardError, match="unsafe destination"):
        await board.pinned_urls(board.FIRST)
