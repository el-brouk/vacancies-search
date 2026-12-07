"""Saved site resolution, readiness, and migration across application restarts."""

import asyncio
from dataclasses import replace

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import database
from app.job_sites import BOARDS, SetupIssue
from app.main import app
from app.models import LocalAccount, Vacancy, VacancyStatus
from app.site_discovery import SiteCheck
from app.scraper.network import BoardError
from app.scraper.search import SearchRequest, SearchResults


@pytest.mark.asyncio
async def test_resolve_sites_locally(client, monkeypatch):
    def unexpected_dns(*args, **kwargs):
        pytest.fail("Saving a site must not resolve a network address")

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", unexpected_dns)
    for entry in ("arbeitnow.com", " HTTPS://WWW.ARBEITNOW.COM.:443/ "):
        result = await client.post("/api/my-sites", json={"entry": entry})
        assert result.status_code == 200
        site, = result.json()
        assert (site["hostname"], site["enabled"], site["site_id"]) == ("www.arbeitnow.com", True, "arbeitnow")
    for entry in ("http://remotive.com", "https://user:secret@remotive.com", "127.1", "[::1]", "0x7f.0x1",
                  "localhost", "board.internal", "jobs.home.arpa", "remotive.com:8080", "remotive.com?",
                  "remotive.com/#", "remotive.com//",
                  "remotive.com/%2e%2e/jobs", "remotive.com/jobs%2fother", "https://[v1.test.org]", "remotive.com\\@unknown.org"):
        response = await client.post("/api/my-sites", json={"entry": entry})
        assert response.status_code == 422, entry
        assert "secret" not in response.text
    result = await client.patch("/api/my-sites/www.arbeitnow.com", json={"enabled": False})
    assert result.json()[0]["enabled"] is False
    assert (await client.post("/api/my-sites", json={"entry": "arbeitnow.com"})).json() == result.json()


@pytest.mark.asyncio
async def test_saved_wellfound_403_uses_reviewed_manual_link(client, monkeypatch):
    async def forbidden(host: str, requested_path: str) -> SiteCheck:
        return SiteCheck(reason="The site check received HTTP 403.")

    with monkeypatch.context() as previous:
        previous.delitem(BOARDS, "wellfound.com")
        previous.setattr("app.api.preferences.check_site", forbidden)
        old = await client.post("/api/my-sites", json={"entry": "wellfound.com"})
        assert old.json()[0]["status"] == "Search method unverified"

    site, = (await client.get("/api/my-sites")).json()
    assert site["status"] == "Search manually" and site["manual_url"] == "https://wellfound.com/jobs"
    assert not site["enabled"] and site["checked_at"] is None
    assert (await client.post("/api/search", json={"keyword": "frontend"})).status_code == 422


@pytest.mark.asyncio
async def test_site_guidance_and_collection_eligibility(client, monkeypatch):
    async def inconclusive(host: str, requested_path: str) -> SiteCheck:
        return SiteCheck(reason="The homepage did not identify a job search page.")

    monkeypatch.setattr("app.api.preferences.check_site", inconclusive)
    calls = []
    issue = SetupIssue("The board needs a login.", "Run the local fixture login command.")

    async def browser_search(request: SearchRequest, scopes) -> SearchResults:
        nonlocal issue
        calls.append("browser")
        issue = SetupIssue("The board login expired.", "Run the local fixture login command again.")
        raise BoardError(issue.reason + " " + issue.action)

    async def feed_search(request: SearchRequest, scopes) -> SearchResults:
        calls.append("feed")
        return SearchResults(results=[], incomplete_reason=None)

    feed = BOARDS["www.arbeitnow.com"]
    monkeypatch.setattr(feed, "collector", feed_search)
    monkeypatch.setitem(BOARDS, "remotive.com", replace(BOARDS["remotive.com"], method="Signed-in browser",
                        check_setup=lambda account: issue, collector=browser_search))
    monkeypatch.setitem(BOARDS, "manual.org", replace(feed, id=None, method="Board website", collector=None,
                        manual_reason="The board permits manual searches only."))
    monkeypatch.setitem(BOARDS, "awaiting.org", replace(feed, id=None, method="Official feed", collector=None))
    expected = [
        ("arbeitnow.com", "Public jobs feed", "Ready to search", "collector", "keyword"),
        ("remotive.com", "Signed-in browser", "Setup required", "login", "local fixture login command"),
        ("manual.org", "Board website", "Search manually", "manual searches", "search page"),
        ("awaiting.org", "Official feed", "Integration needed", "official search method", "integration"),
        ("unreviewed.org", "Unknown", "Search method unverified", "did not identify", "again"),
    ]
    for entry, method, status, reason, action in expected:
        response = await client.post("/api/my-sites", json={"entry": entry})
        site = response.json()[-1]
        assert (site["method"], site["status"], site["enabled"]) == (method, status, status == "Ready to search")
        assert reason in site["reason"] and action in site["action"]
        assert site["manual_url"] == {"arbeitnow.com": "https://www.arbeitnow.com/", "remotive.com": "https://remotive.com/", "manual.org": "https://manual.org/jobs", "awaiting.org": "https://awaiting.org/"}.get(entry)
        assert (await client.get("/api/my-sites")).json() == response.json()
        if not site["enabled"]:
            assert (await client.patch(f"/api/my-sites/{entry}", json={"enabled": True})).status_code == 422

    payload = {"keyword": "engineer"}
    assert (await client.post("/api/search", json=payload)).status_code == 200
    assert calls == ["feed"]
    issue = None
    # Setup completion makes the collector available. Selection is still explicit.
    assert (await client.post("/api/search", json=payload)).status_code == 200
    assert calls == ["feed", "feed"]
    assert (await client.patch("/api/my-sites/remotive.com", json={"enabled": True})).status_code == 200
    response = await client.post("/api/search?site=remotive", json=payload)
    assert response.status_code == 502 and "login command again" in response.json()["detail"]
    expired = (await client.get("/api/my-sites")).json()[1]
    assert expired["status"] == "Setup required" and "expired" in expired["reason"]
    assert "login command again" in expired["action"]
    assert (await client.post("/api/search", json=payload)).status_code == 200
    assert (await client.post("/api/search?site=remotive", json=payload)).status_code == 422
    assert calls == ["feed", "feed", "browser", "feed"]


@pytest_asyncio.fixture
async def disk_sessions(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'saved.db'}")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setattr(database, "async_session_factory", sessions)
    await database.create_db_and_tables()
    try:
        yield engine, sessions
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_independent_edits_from_two_tabs(disk_sessions):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1") as client:
        assert (await client.post("/api/auth/setup", json={"username": "user", "password": "test"})).status_code == 201
        assert (await client.post("/api/my-sites", json={"entry": "remotive.com"})).status_code == 200
        results = await asyncio.gather(
            client.delete("/api/my-sites/remotive.com"),
            client.post("/api/my-sites", json={"entry": "arbeitnow.com"}),
            client.put("/api/preferences", json={"remote_only": True}),
        )
        assert all(response.status_code == 200 for response in results)
        site, = (await client.get("/api/my-sites")).json()
        assert site["hostname"] == "www.arbeitnow.com"
        assert (await client.get("/api/preferences")).json()["remote_only"] is True


@pytest.mark.asyncio
async def test_migrate_selection_and_keep_explicit_empty_on_restart(disk_sessions):
    engine, sessions = disk_sessions
    credentials = {"username": "tester", "password": "test"}
    filters = {"remote_only": True, "period_days": 7, "description_keywords": ["Python"]}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1") as client:
        assert (await client.post("/api/auth/setup", json=credentials)).status_code == 201
        async with sessions.begin() as session:
            await session.execute(update(LocalAccount).values(search_preferences={**filters, "site_ids": ["remotive"]}))
            session.add(Vacancy(title="Engineer", url="https://remotive.com/remote-jobs/software/dev-1",
                                status=VacancyStatus.FAVORITE))
        await engine.dispose()
        await database.create_db_and_tables()
        site, = (await client.get("/api/my-sites")).json()
        assert site["hostname"] == "remotive.com" and site["enabled"]
        assert (await client.get("/api/preferences")).json() == filters
        assert (await client.get("/api/vacancies")).json()[0]["status"] == "favorite"
        assert (await client.delete("/api/my-sites/remotive.com")).json() == []
        assert (await client.post("/api/auth/logout")).status_code == 204
        await engine.dispose()
        await database.create_db_and_tables()
        assert (await client.post("/api/auth/login", json=credentials)).status_code == 200
        assert (await client.get("/api/my-sites")).json() == []
        assert (await client.get("/api/preferences")).json() == filters
        for suffix in ("", "?site=remotive"):
            response = await client.post("/api/search" + suffix, json={"keyword": "dev"})
            assert response.status_code == 422 and "Add or enable" in response.json()["detail"]


@pytest.mark.asyncio
async def test_employer_pages_search_in_saved_order(client, monkeypatch):
    from app.scraper import arbeitnow

    calls = []
    async def read(connection, url):
        calls.append(url)
        employers = ["other"] * 21 + ["second", "first", "first"]
        rows = [{"title": "Engineer", "remote": True,
                 "url": f"https://www.arbeitnow.com/jobs/companies/{company}/job-{index}"}
                for index, company in enumerate(employers)]
        return arbeitnow.Page.model_validate({"data": [*rows, rows[-1]], "links": {"next": None}})

    monkeypatch.setattr(arbeitnow, "fetch_page", read)
    base = "/api/my-sites"
    for company in ["first", "second"]:
        response = await client.post(base, json={"entry": f"https://{arbeitnow.HOST}/jobs/companies/{company}"})
        assert response.status_code == 200
    first, second = response.json()
    assert first["entry_id"] != second["entry_id"]
    assert (await client.get(base)).json() == response.json()
    payload = {"keyword": " engineer ", "remote_only": True}
    async def urls(query):
        response = await client.post("/api/search" + query, json=payload)
        assert response.status_code == 200
        return [row["url"] for row in response.json()["results"]]

    assert await urls("?site=arbeitnow") == [first["url"] + "/job-22", first["url"] + "/job-23", second["url"] + "/job-21"]
    assert calls == [arbeitnow.FIRST]
    assert await urls("?entry_id=" + second["entry_id"]) == [second["url"] + "/job-21"]
    await client.patch(base + "/" + second["entry_id"], json={"enabled": False})
    await client.delete(base + "/" + first["entry_id"])
    manual = (await client.post(base, json={"entry": "www.arbeitnow.com/jobs/locations/berlin"})).json()[-1]
    assert manual["status"] == "Integration needed" and manual["manual_url"] == manual["url"]
    for entry in [first, second, manual]:
        assert (await client.post("/api/search?entry_id=" + entry["entry_id"], json=payload)).status_code == 422
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_documented_company_query_and_board_cap(client, monkeypatch):
    from app.scraper import remotive

    jobs = [{"id": i, "company_name": "Acme Labs" if i >= 25 else "Elsewhere", "title": "Dev",
             "url": f"https://remotive.com/remote-jobs/software/dev-{i}"} for i in range(28)]
    async def read():
        return remotive.Feed.model_validate({"jobs": jobs})
    monkeypatch.setattr(remotive, "read_feed", read)
    base = "/api/my-sites"
    entry = "https://remotive.com/api/remote-jobs?company_name=acme%20labs"
    site, = (await client.post(base, json={"entry": entry})).json()
    assert site["url"].endswith("?company_name=acme+labs") and site["enabled"]
    assert (await client.post(base, json={"entry": entry.replace("%20", "+")})).json() == [site]
    await client.post(base, json={"entry": "remotive.com"})
    response = await client.post("/api/search?site=remotive", json={"keyword": "dev"})
    assert [row["url"] for row in response.json()["results"]] == [row["url"] for row in jobs[25:] + jobs[:17]]
    for query in ("token=private", "company_name=acme&token=private", "company_name=a&company_name=b"):
        result = await client.post(base, json={"entry": entry.split("?")[0] + "?" + query})
        assert result.status_code == 422 and "private" not in result.text


@pytest.mark.asyncio
async def test_rvc_job_pages_use_manual_search_without_fetching(client, monkeypatch):
    def unexpected_dns(*args, **kwargs):
        pytest.fail("RVC manual search made an outbound request")
    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", unexpected_dns)
    for url in ["https://app.rvc.global/jobs", "https://app.rvc.global/jobs/junior"]:
        response = await client.post("/api/my-sites", json={"entry": url})
        entry = response.json()[-1]
        assert entry["name"] == "RVC" and entry["status"] == "Search manually"
        assert entry["manual_url"] == entry["url"] == url and not entry["enabled"]
        assert (await client.patch("/api/my-sites/" + entry["entry_id"], json={"enabled": True})).status_code == 422
        assert (await client.post("/api/search?entry_id=" + entry["entry_id"], json={"keyword": "dev"})).status_code == 422
    assert (await client.get("/api/my-sites")).json() == response.json()


@pytest.mark.asyncio
@pytest.mark.parametrize(("url", "status", "link"), [
    ("https://career.habr.com/vacancies", "Ready to search", "https://career.habr.com/vacancies"),
    ("https://hirify.me/", "Setup required", "https://hirify.me/"),
    ("https://geekjob.ru/", "Search access needs review", "https://geekjob.ru/vacancies"),
])
async def test_registered_saved_pages(client, url, status, link, monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "hirify_api_key", None)
    site, = (await client.post("/api/my-sites", json={"entry": url})).json()
    assert (site["status"], site["manual_url"]) == (status, link)
    assert site["enabled"] == (status == "Ready to search")
    assert (await client.get("/api/my-sites")).json() == [site]
