"""Search the current feed and refresh listing metadata in one transaction."""

from asyncio import gather
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy.dialects.sqlite import insert

from app.api.auth import Account, Database
from app.api.preferences import persist, preferences_for_edit
from app.job_sites import BOARDS, Board, SavedSite, SearchPreferences, describe_site
from app.models import Vacancy
from app.scraper.network import BoardError
from app.scraper.search import SearchRequest, SearchResults, SiteId

router = APIRouter(tags=["search"])


@router.get("/sites")
async def sites() -> dict[SiteId, str]:
    return {board.id: board.name for board in BOARDS.values() if board.id and board.collector}


async def site_matches(board: Board, entries: list[SavedSite], request: SearchRequest) -> SearchResults | str:
    if board.collector is None or board.listing_links is None:
        raise RuntimeError("Ready site has no collector")
    try:
        scopes = []
        for entry in entries:
            scope = board.scope(entry.path)
            if scope is None:
                raise BoardError("This collector does not support the saved page.")
            scopes.append(scope)
        outcome = await board.collector(request, scopes)
        for row in outcome.results:
            if row.site != board.id:
                raise BoardError("The collector returned a listing from another board.")
            try:
                row.url = board.listing_links.canonical(row.url)
            except ValueError:
                raise BoardError("The collector returned an unsupported listing destination.") from None
        return outcome
    except BoardError as error:
        return f"{board.name}: {error}"


@router.post("/search", response_model=SearchResults)
async def search(payload: SearchRequest, account: Account, session: Database,
                 site: SiteId | None = None, entry_id: Annotated[list[str] | None, Query()] = None) -> SearchResults:
    supplied = payload.model_dump(exclude_unset=True, exclude={"keyword"})
    stored = (await preferences_for_edit(account, session) if supplied and site is None and entry_id is None
              else SearchPreferences.model_validate(account.search_preferences))
    requested = set(entry_id or [])
    found: set[str] = set()
    eligible: dict[SiteId, list[SavedSite]] = {}
    for entry in stored.saved_sites:
        details = describe_site(entry, account)
        if details.enabled and details.site_id and (not requested or entry.entry_id in requested):
            found.add(entry.entry_id)
            eligible.setdefault(details.site_id, []).append(entry)
    if requested and (requested != found or site is not None and set(eligible) != {site}):
        raise HTTPException(422, "A selected page is no longer available. Reload My job sites and retry.")
    if not eligible:
        raise HTTPException(422, "Add or enable a ready site in My job sites to search.")
    if site is not None and site not in eligible:
        raise HTTPException(422, "Choose an enabled, ready site from My job sites.")
    applied = stored.model_copy(update=supplied)
    if supplied and site is None and entry_id is None:
        await persist(applied, account, session)
    request = SearchRequest(keyword=payload.keyword, **applied.model_dump(exclude={"saved_sites"}))
    groups = [eligible[site]] if site is not None else eligible.values()
    outcomes = await gather(*(site_matches(BOARDS[entries[0].hostname], entries, request) for entries in groups))
    pages = [outcome for outcome in outcomes if isinstance(outcome, SearchResults)]
    reasons = (outcome if isinstance(outcome, str) else outcome.incomplete_reason for outcome in outcomes)
    reason = " ".join(message for message in reasons if message)
    if not pages:
        raise HTTPException(502, reason)
    matches = SearchResults(results=[row for page in pages for row in page.results[:20]],
                            incomplete_reason=reason or None)
    if matches.results:
        statement = insert(Vacancy).values([
            {"board_identity": row.board_identity, "url": row.url, "title": row.title, "company": row.company or ""}
            for row in matches.results
        ])
        await session.execute(statement.on_conflict_do_update(
            set_={"board_identity": statement.excluded.board_identity, "url": statement.excluded.url,
                  "title": statement.excluded.title, "company": statement.excluded.company},
        ))
        await session.commit()
    return matches
