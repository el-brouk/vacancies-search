"""Integration checks for the local account and selected-board search."""

import pytest
from httpx import AsyncClient

from app.scraper import arbeitnow, remotive
from app.scraper.network import BoardError
from app.scraper.search import SearchRequest, SearchResults

PASSWORD = {"password": "🌱abc"}


@pytest.mark.asyncio
async def test_session_lifecycle(guest: AsyncClient, monkeypatch) -> None:
    for method, path in [("POST", "search"), ("GET", "profile"), ("GET", "vacancies"),
                         ("GET", "sources"), ("PUT", "preferences"), ("GET", "sites")]:
        assert (await guest.request(method, f"/api/{path}", json={})).status_code == 401
    assert (await guest.get("/api/auth/status")).json()["setup_required"]
    for invalid in ("abc", "abcde"):
        assert (await guest.post("/api/auth/setup", json={"password": invalid})).status_code == 422
    created = await guest.post("/api/auth/setup", json=PASSWORD)
    assert created.status_code == 201 and "HttpOnly" in created.headers["set-cookie"]
    token = guest.cookies["vacancies_session"]
    assert (await guest.post("/api/auth/setup", json=PASSWORD)).status_code == 409
    assert (await guest.get("/api/preferences")).json()["site_ids"] == ["arbeitnow"]
    preferences = {"site_ids": ["arbeitnow", "remotive"], "remote_only": True,
                   "period_days": 14, "description_keywords": ["Python"]}
    for selection in [[], ["unknown"], ["remotive", "remotive"]]:
        assert (await guest.put("/api/preferences", json={**preferences, "site_ids": selection})).status_code == 422
        assert (await guest.post("/api/search", json={"keyword": "dev", "site_ids": selection})).status_code == 422
    assert (await guest.put("/api/preferences", json=preferences)).json() == preferences
    assert (await guest.post("/api/auth/logout")).status_code == 204
    assert (await guest.get("/api/preferences", headers={"Cookie": f"vacancies_session={token}"})).status_code == 401
    assert (await guest.post("/api/search", json={"keyword": "dev"})).status_code == 401
    assert (await guest.post("/api/auth/login", json={"password": "incorrect"})).status_code == 401
    assert (await guest.post("/api/auth/login", json=PASSWORD)).status_code == 200
    assert (await guest.get("/api/preferences")).json() == preferences
    monkeypatch.setattr("app.api.auth.time", lambda: float("inf"))
    assert (await guest.post("/api/search", json={"keyword": "dev"})).status_code == 401


@pytest.mark.asyncio
async def test_board_selection_merging_and_failures(client: AsyncClient, monkeypatch) -> None:
    calls = []
    async def first(request: SearchRequest) -> SearchResults:
        calls.append(("arbeitnow", request.keyword))
        return SearchResults(results=[arbeitnow.FeedListing(
            title="Developer", url=f"https://www.arbeitnow.com/jobs/companies/acme/dev-{i}")
            for i in range(20)], incomplete_reason=None)

    jobs = [dict(id=i, title="Developer Engineer", company_name="Acme",
                 url=f"https://remotive.com/remote-jobs/software/dev-{i}", description="Python")
            for i in range(20)]
    async def feed() -> remotive.Feed:
        calls.append(("remotive", "feed"))
        return remotive.Feed.model_validate({"jobs": [jobs[0], *jobs]})

    monkeypatch.setattr("app.api.search.search_board", first)
    monkeypatch.setattr(remotive, "read_feed", feed)
    url = "/api/search"
    response = await client.post(url, json={"keyword": "developer", "site_ids": ["arbeitnow", "remotive"]})
    rows = response.json()["results"]
    assert [row["site"] for row in rows] == ["arbeitnow"] * 20 + ["remotive"] * 20
    assert len({row["url"] for row in rows}) == 40
    assert [row["url"] for row in rows[20:]] == [job["url"] for job in jobs[:20]]
    calls.clear()
    assert (await client.post(url, json={"keyword": "engineer", "site_ids": ["remotive"],
                                         "remote_only": True, "description_keywords": ["PYTHON"]})).status_code == 200
    assert calls == [("remotive", "feed")]
    calls.clear()
    assert (await client.put("/api/preferences", json={"site_ids": ["arbeitnow", "remotive"]})).status_code == 200
    response = await client.post(url + "?site=remotive", json={"keyword": "dev", "site_ids": ["arbeitnow", "remotive"]})
    assert len(response.json()["results"]) == 20 and calls == [("remotive", "feed")]
    assert (await client.get("/api/preferences")).json()["site_ids"] == ["arbeitnow", "remotive"]
    jobs[0]["url"] = "https://remotive.com/remote-jobs/software/renamed-0"
    assert len((await client.post(url, json={"keyword": "dev", "site_ids": ["remotive"]})).json()["results"]) == 20
    saved = (await client.get("/api/vacancies")).json()
    assert len(saved) == 40 and any(r["url"] == jobs[0]["url"] for r in saved)
    assert (await client.post(url, json={"keyword": "dev", "period_days": 1})).json()["results"] == []

    async def unavailable(request: SearchRequest) -> SearchResults:
        raise BoardError("Feed unavailable. Try again later.")

    monkeypatch.setattr("app.api.search.search_board", unavailable)
    response = await client.post(url, json={"keyword": "dev", "period_days": None, "site_ids": ["arbeitnow", "remotive"]})
    assert len(response.json()["results"]) == 20 and "Arbeitnow" in response.json()["incomplete_reason"]
    assert (await client.post(url, json={"keyword": "dev", "site_ids": ["arbeitnow"]})).status_code == 502
