import asyncio

import httpx
import pytest

from app.scraper import network, remotive


@pytest.mark.asyncio
@pytest.mark.parametrize(("status", "retry_after", "delay"), [
    (429, "120", 120),
    (503, "Thu, 01 Jan 1970 00:18:40 GMT", 120),
    (200, None, remotive.FAILURE_COOLDOWN),  # Malformed feed
])
async def test_refresh_failure_cooldown(monkeypatch: pytest.MonkeyPatch, status: int,
                                        retry_after: str | None, delay: int) -> None:
    now = 1000
    calls = 0

    async def addresses(*args: object) -> list[httpx.URL]:
        return [httpx.URL("https://8.8.8.8/api/remote-jobs")]

    def feed(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(status, headers={"Retry-After": retry_after} if retry_after else {}, json={})
        return httpx.Response(200, json={"jobs": []})

    client = httpx.AsyncClient
    monkeypatch.setattr(network, "pinned_urls", addresses)
    monkeypatch.setattr(network, "time", lambda: now)
    monkeypatch.setattr(remotive, "monotonic", lambda: now)
    monkeypatch.setattr(remotive, "_cache", None)
    monkeypatch.setattr(remotive, "_refresh_at", 0)
    monkeypatch.setattr(remotive, "_lock", asyncio.Lock())
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: client(transport=httpx.MockTransport(feed), **kwargs))

    failures = await asyncio.gather(remotive.read_feed(), remotive.read_feed(), return_exceptions=True)
    assert all(isinstance(error, network.BoardError) for error in failures)
    assert str(failures[0]) == str(failures[1])
    now += delay - 1
    with pytest.raises(network.BoardError):
        await remotive.read_feed()
    assert calls == 1
    now += 1
    assert (await remotive.read_feed()).jobs == []
    assert (await remotive.read_feed()).jobs == []
    assert calls == 2
