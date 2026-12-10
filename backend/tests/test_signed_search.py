"""Integration checks for the local account and selected-board search."""

import pytest
from httpx import AsyncClient

from app.job_sites import BOARDS
from app.scraper import arbeitnow, remotive
from app.scraper.network import BoardError
from app.scraper.search import SearchRequest, SearchResults

CREDENTIALS = {"username": "Tester", "password": "🌱abc"}


@pytest.mark.asyncio
async def test_session_lifecycle(guest: AsyncClient, monkeypatch) -> None:
    for method, path in [("POST", "search"), ("GET", "profile"), ("GET", "vacancies"),
                         ("GET", "sources"), ("PUT", "preferences"), ("GET", "sites"), ("POST", "my-sites"),
                         ("DELETE", "my-sites/remotive.com"), ("PATCH", "my-sites/remotive.com")]:
        assert (await guest.request(method, f"/api/{path}", json={})).status_code == 401
    assert (await guest.get("/api/auth/status")).json()["setup_required"]
    missing_username = await guest.post("/api/auth/setup", json={"password": CREDENTIALS["password"]})
    assert missing_username.status_code == 422
    assert CREDENTIALS["password"] not in missing_username.text
    for invalid in ("abc", "abcde"):
        assert (await guest.post("/api/auth/setup", json={**CREDENTIALS, "password": invalid})).status_code == 422
    created = await guest.post("/api/auth/setup", json=CREDENTIALS)
    assert created.status_code == 201 and "HttpOnly" in created.headers["set-cookie"]
    token = guest.cookies["vacancies_session"]
    assert (await guest.post("/api/auth/setup", json=CREDENTIALS)).status_code == 409
    assert (await guest.get("/api/my-sites")).json() == []
    preferences = {"remote_only": True,
                   "period_days": 14, "description_keywords": ["Python"]}
    for selection in [[], ["unknown"], ["remotive", "remotive"]]:
        assert (await guest.put("/api/preferences", json={**preferences, "site_ids": selection})).status_code == 422
        assert (await guest.post("/api/search", json={"keyword": "dev", "site_ids": selection})).status_code == 422
    assert (await guest.put("/api/preferences", json=preferences)).json() == preferences
    assert (await guest.post("/api/auth/logout")).status_code == 204
    assert (await guest.get("/api/preferences", headers={"Cookie": f"vacancies_session={token}"})).status_code == 401
    assert (await guest.post("/api/search", json={"keyword": "dev"})).status_code == 401
    assert (await guest.post("/api/auth/login", json={**CREDENTIALS, "password": "incorrect"})).status_code == 401
    assert (await guest.post("/api/auth/login", json=CREDENTIALS)).status_code == 200
    assert (await guest.get("/api/preferences")).json() == preferences
    monkeypatch.setattr("app.api.auth.time", lambda: float("inf"))
    assert (await guest.post("/api/search", json={"keyword": "dev"})).status_code == 401


@pytest.mark.asyncio
async def test_saved_board_selection_and_failures(client: AsyncClient, monkeypatch) -> None:
    calls = []
    async def first(request: SearchRequest, scopes) -> SearchResults:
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

    monkeypatch.setattr(BOARDS[arbeitnow.HOST], "collector", first)
    monkeypatch.setattr(remotive, "read_feed", feed)
    url = "/api/search"
    for host in (arbeitnow.HOST, remotive.HOST):
        assert (await client.post("/api/my-sites", json={"entry": host})).status_code == 200
    response = await client.post(url, json={"keyword": "developer"})
    rows = response.json()["results"]
    assert [row["site"] for row in rows] == ["arbeitnow"] * 20 + ["remotive"] * 20
    assert len({row["url"] for row in rows}) == 40
    assert [row["url"] for row in rows[20:]] == [job["url"] for job in jobs[:20]]
    calls.clear()
    assert (await client.delete(f"/api/my-sites/{arbeitnow.HOST}")).status_code == 200
    stale = {"keyword": "dev", "site_ids": ["arbeitnow", "remotive"]}
    for endpoint in (url, url + "?site=arbeitnow"):
        assert (await client.post(endpoint, json=stale)).status_code == 422
    assert (await client.post(url + "?site=arbeitnow", json={"keyword": "dev"})).status_code == 422
    assert (await client.post(url, json={"keyword": "engineer",
                                         "remote_only": True, "description_keywords": ["PYTHON"]})).status_code == 200
    assert calls == [("remotive", "feed")]
    calls.clear()
    assert (await client.post("/api/my-sites", json={"entry": arbeitnow.HOST})).status_code == 200
    response = await client.post(url + "?site=remotive", json={"keyword": "dev"})
    assert len(response.json()["results"]) == 20 and calls == [("remotive", "feed")]
    jobs[0]["url"] = "https://remotive.com/remote-jobs/software/renamed-0"
    assert len((await client.post(url + "?site=remotive", json={"keyword": "dev"})).json()["results"]) == 20
    saved = (await client.get("/api/vacancies")).json()
    assert len(saved) == 40 and any(r["url"] == jobs[0]["url"] for r in saved)
    assert (await client.post(url + "?site=remotive", json={"keyword": "dev", "period_days": 1})).json()["results"] == []

    async def unavailable(request: SearchRequest, scopes) -> SearchResults:
        raise BoardError("Feed unavailable. Try again later.")

    monkeypatch.setattr(BOARDS[arbeitnow.HOST], "collector", unavailable)
    response = await client.post(url, json={"keyword": "dev", "period_days": None})
    assert len(response.json()["results"]) == 20 and "Arbeitnow" in response.json()["incomplete_reason"]
    assert (await client.post(url + "?site=arbeitnow", json={"keyword": "dev"})).status_code == 502


@pytest.mark.asyncio
async def test_login_cooldown(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.api import auth

    from datetime import datetime

    now = int(datetime(2026, 1, 15, 23, 59, 50).timestamp())
    monkeypatch.setattr(auth, "time", lambda: now)
    credentials = {"username": "TESTER", "password": "test"}

    async def login(username: str, password: str):
        return await client.post("/api/auth/login", json={"username": username, "password": password})

    assert (await login("somebody", credentials["password"])).status_code == 401
    for _ in range(4):
        assert (await client.post("/api/auth/login", json=credentials)).status_code == 200
    assert (await login("tester", "incorrect")).status_code == 401
    response = await login("tester", "incorrect")
    assert response.status_code == 429 and response.headers["retry-after"] == "10"
    with monkeypatch.context() as blocked:
        blocked.setattr(auth, "password_digest", lambda *_: pytest.fail("Hash during cooldown"))
        assert (await client.post("/api/auth/login", json=credentials)).status_code == 429
    now += 10
    assert (await client.post("/api/auth/login", json=credentials)).status_code == 200


@pytest.mark.asyncio
async def test_partial_search_without_matches(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    async def repeated_page(url: str) -> arbeitnow.Page:
        return arbeitnow.Page.model_validate({
            "data": [{"title": "Designer", "url": "https://www.arbeitnow.com/jobs/companies/acme/design"}],
            "links": {"next": url},
        })

    async def collect(request: SearchRequest, scopes) -> SearchResults:
        return await arbeitnow.collect(request, repeated_page)

    assert (await client.post("/api/my-sites", json={"entry": arbeitnow.HOST})).status_code == 200
    monkeypatch.setattr(BOARDS[arbeitnow.HOST], "collector", collect)
    response = await client.post("/api/search?site=arbeitnow", json={"keyword": "engineer"})
    assert response.status_code == 200
    assert response.json()["results"] == []
    assert "repeated a page" in response.json()["incomplete_reason"]


@pytest.mark.asyncio
async def test_registration_replaces_password_only_account_and_survives_restart(tmp_path, monkeypatch) -> None:
    import asyncio
    from httpx import ASGITransport
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app import database
    from app.api.auth import password_digest
    from app.main import app

    url = f"sqlite+aiosqlite:///{tmp_path / 'legacy.db'}"
    engine = create_async_engine(url)
    salt = "12" * 16
    async with engine.begin() as connection:
        await connection.exec_driver_sql("""
            CREATE TABLE localaccount (id INTEGER PRIMARY KEY, password_hash TEXT NOT NULL,
                session_digest TEXT, expires_at INTEGER NOT NULL, search_preferences JSON NOT NULL)
        """)
        await connection.exec_driver_sql("INSERT INTO localaccount VALUES (1, ?, NULL, 0, ?)",
                                         (salt + ":" + password_digest("🌱abc", salt), '{"site_ids":["remotive"]}'))
    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setattr(database, "async_session_factory", async_sessionmaker(engine, expire_on_commit=False))
    try:
        await database.create_db_and_tables()
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            assert (await client.get("/api/auth/status")).json() == {"setup_required": True, "signed_in": False}
            assert (await client.post("/api/auth/upgrade", json=CREDENTIALS)).status_code == 404
            assert (await client.get("/api/preferences")).status_code == 401
            assert (await client.post("/api/auth/setup", json=CREDENTIALS)).status_code == 201
            assert (await client.get("/api/my-sites")).json() == []
            assert (await client.post("/api/auth/logout")).status_code == 204
            assert (await client.post("/api/auth/login", json=CREDENTIALS)).status_code == 200
            failures = await asyncio.gather(*(client.post("/api/auth/login", json={**CREDENTIALS, "password": "wrong"})
                                              for _ in range(4)))
            assert sorted(response.status_code for response in failures) == [401, 401, 429, 429]
            await engine.dispose()
            await database.create_db_and_tables()
            assert (await client.post("/api/auth/login", json=CREDENTIALS)).status_code == 429
    finally:
        await engine.dispose()
