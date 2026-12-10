"""Verification runs only on explicit save and never grants collector access."""

import asyncio

import httpx
import pytest

from app import site_discovery as discovery
from app.scraper.network import BoardError


@pytest.mark.asyncio
async def test_save_discovers_methods_and_rechecks_existing_entry(client, monkeypatch):
    calls = []
    html = b'<a href="/find-jobs">Find Jobs</a><a href="https://elsewhere.org/jobs">Jobs</a>'

    async def read(connection, host, path):
        calls.append((host, path))
        return html if path != "/robots.txt" else b"User-agent: *\nAllow: /"

    monkeypatch.setattr(discovery, "read_public_page", read)
    base = "/api/my-sites"
    response = await client.post(base, json={"entry": "https://careers.org/find-jobs"})
    assert response.status_code == 200
    site, = response.json()
    assert site["status"] == "Search access needs review" and site["manual_url"] == "https://careers.org/find-jobs"
    assert site["checked_at"] and not site["enabled"]
    assert (await client.get(base)).json() == response.json()
    assert (await client.post("/api/search", json={"keyword": "dev"})).status_code == 422
    assert calls == [("careers.org", "/robots.txt"), ("careers.org", "/find-jobs")]

    for html, method in [
        (b'<link rel="alternate" type="application/atom+xml" title="Jobs" href="/jobs.atom">', "Atom job feed"),
        (b'<link rel="alternate" type="application/rss+xml" title="Job vacancies" href="/jobs.xml">', "RSS job feed"),
        (b'<a href="/docs">Public jobs API</a>', "Jobs API documentation"),
    ]:
        response = await client.post(base, json={"entry": "careers.org"})
        deep, site = response.json()
        assert deep["entry_id"] != site["entry_id"]
        assert (site["status"], site["method"], site["enabled"]) == ("Method discovered", method, False)
        assert (await client.patch(base + "/careers.org", json={"enabled": True})).status_code == 422
    html = b'<base href="https://other.org/"><a href="/find-jobs">Find Jobs</a>'
    deep, _ = (await client.post(base, json={"entry": "careers.org/find-jobs"})).json()
    assert deep["manual_url"] == "https://careers.org/find-jobs"
    _, site = (await client.post(base, json={"entry": "careers.org"})).json()
    assert site["status"] == "Search method unverified" and site["manual_url"] == "https://careers.org/"


@pytest.mark.asyncio
@pytest.mark.parametrize("blocked", [True, False])
async def test_inconclusive_check_is_saved(client, monkeypatch, blocked):
    async def read(connection, host, path):
        assert path == "/robots.txt"
        if blocked:
            return b"User-agent: *\nDisallow: /"
        raise httpx.ConnectError("private diagnostic")

    monkeypatch.setattr(discovery, "read_public_page", read)
    response = await client.post("/api/my-sites", json={"entry": "careers.org"})
    site, = response.json()
    assert site["status"] == "Search method unverified"
    assert ("robots rules" if blocked else "HTTPS check") in site["reason"]
    assert "private diagnostic" not in response.text
    assert (await client.get("/api/my-sites")).json() == response.json()


@pytest.mark.asyncio
async def test_overlapping_robots_rules_and_unreadable_homepage(monkeypatch):
    rules = b"User-agent: *\nAllow: /\nDisallow: /*$"
    paths = []
    async def read(connection, host, path):
        paths.append(path)
        return rules if path == "/robots.txt" else b"<![unknown group]>"

    monkeypatch.setattr(discovery, "read_public_page", read)
    result = await discovery.check_site("careers.org", "")
    assert "robots rules" in result.reason and paths == ["/robots.txt"]
    rules = b""
    result = await discovery.check_site("careers.org", "")
    assert "HTML" in result.reason and result.manual_path is None


@pytest.mark.asyncio
async def test_discovery_connections_are_pinned_and_bounded(monkeypatch):
    addresses = ["8.8.8.8"]
    async def resolve(*args, **kwargs):
        return [(2, 1, 6, "", (ip, 443)) for ip in addresses]

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolve)
    large_page = b"x" * (1024 * 1024 + 1)
    responses = [(302, b""), (200, b"x" * (4 * 1024 * 1024 + 1)), (200, large_page), (200, large_page)]
    def serve(request):
        assert request.url.host == "8.8.8.8"
        assert request.headers["Host"] == request.extensions["sni_hostname"] == "careers.org"
        status, content = responses.pop(0)
        return httpx.Response(status, stream=httpx.ByteStream(content),
                              headers={"location": "https://another.org/", "content-type": "text/plain" if request.url.path == "/robots.txt" else "text/html"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        for reason in ("302", "HTML page exceeds the 4 MiB"):
            with pytest.raises(BoardError, match=reason):
                await discovery.read_public_page(client, "careers.org", "/")
        assert await discovery.read_public_page(client, "careers.org", "/") == large_page
        with pytest.raises(BoardError, match="robots.txt exceeds the 1 MiB"):
            await discovery.read_public_page(client, "careers.org", "/robots.txt")
        addresses.append("127.0.0.1")
        with pytest.raises(BoardError, match="unsafe destination"):
            await discovery.read_public_page(client, "careers.org", "/")


@pytest.mark.asyncio
@pytest.mark.parametrize(("html", "reason"), [
    (b'<form><input type="password"></form>', "login"),
    (b'<div class="cf-turnstile"></div>', "verification"),
])
async def test_deep_page_challenge_stays_manual(client, monkeypatch, html, reason):
    calls = []
    async def read(connection, host, path):
        calls.append(path)
        return b"User-agent: *\nDisallow: /\nAllow: /employers/acme/" if path == "/robots.txt" else html

    monkeypatch.setattr(discovery, "read_public_page", read)
    entry = "https://careers.org/employers/acme/"
    site, = (await client.post("/api/my-sites", json={"entry": entry})).json()
    assert reason in site["reason"] and site["manual_url"] == site["url"] == entry
    assert not site["enabled"] and (await client.get("/api/my-sites")).json() == [site]
    assert calls == ["/robots.txt", "/employers/acme/"]
    relative = discovery.published_methods(b'<a href="openings">Find jobs</a>', "careers.org", "/employers/acme/")
    assert relative.manual_path == "/employers/acme/openings"


@pytest.mark.asyncio
async def test_board_wait_applies_to_other_pages(client, monkeypatch):
    calls = []
    async def read(connection, host, path):
        calls.append(path)
        error = discovery.PageUnavailable("The board asked to retry later (HTTP 429).")
        error.retry_after = 120
        raise error
    monkeypatch.setattr(discovery, "read_public_page", read)
    site, = (await client.post("/api/my-sites", json={"entry": "careers.org/team"})).json()
    assert "429" in site["reason"]
    assert (await client.post("/api/my-sites", json={"entry": "careers.org/other"})).status_code == 429
    assert calls == ["/robots.txt"]


@pytest.mark.asyncio
async def test_redirect_rechecks_robots_and_uses_final_page_for_links(monkeypatch):
    calls = []
    rules = b"User-agent: *\nDisallow: /teams/"
    async def read(connection, host, path):
        calls.append(path)
        if path == "/robots.txt":
            return rules
        if path == "/start":
            raise discovery.PageRedirect("/teams/acme/")
        return b'<a href="jobs">Find jobs</a>'

    monkeypatch.setattr(discovery, "read_public_page", read)
    denied = await discovery.check_site("careers.org", "/start")
    assert "robots" in denied.reason and calls == ["/robots.txt", "/start"]
    rules = b""
    result = await discovery.check_site("careers.org", "/start")
    assert result.manual_path == "/teams/acme/jobs"
    assert calls[-3:] == ["/robots.txt", "/start", "/teams/acme/"]


@pytest.mark.asyncio
async def test_private_page_cannot_be_saved_as_a_manual_destination(client, monkeypatch):
    async def resolve(*args, **kwargs):
        return [(2, 1, 6, "", ("127.0.0.1", 443))]
    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolve)
    result = await client.post("/api/my-sites", json={"entry": "careers.org/team"})
    assert result.status_code == 422 and "unsafe destination" in result.json()["detail"]
    assert (await client.get("/api/my-sites")).json() == []
