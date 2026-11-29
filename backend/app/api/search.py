"""Search the current feed and refresh listing metadata in one transaction."""

from asyncio import gather

from fastapi import APIRouter, HTTPException
from sqlalchemy.dialects.sqlite import insert

from app.api.auth import Account, Database
from app.models import Vacancy
from app.scraper.arbeitnow import search_board
from app.scraper.remotive import search_board as search_remotive
from app.scraper.network import BoardError
from app.scraper.search import SearchPreferences, SearchRequest, SearchResults, SITES, SiteId

router = APIRouter(tags=["search"])


@router.get("/sites")
async def sites() -> dict[SiteId, str]:
    return SITES


@router.get("/preferences")
async def preferences(account: Account) -> SearchPreferences:
    return SearchPreferences.model_validate(account.search_preferences)


@router.put("/preferences")
async def save_preferences(payload: SearchPreferences, account: Account, session: Database) -> SearchPreferences:
    account.search_preferences = payload.model_dump()
    await session.commit()
    return payload


async def site_matches(site: SiteId, request: SearchRequest) -> SearchResults | str:
    collector = {"arbeitnow": search_board, "remotive": search_remotive}[site]
    try:
        return await collector(request)
    except BoardError as error:
        return f"{SITES[site]}: {error}"


@router.post("/search", response_model=SearchResults)
async def search(payload: SearchRequest, account: Account, session: Database,
                 site: SiteId | None = None) -> SearchResults:
    stored = SearchPreferences.model_validate(account.search_preferences)
    supplied = payload.model_dump(exclude_unset=True, exclude={"keyword"})
    applied = stored.model_copy(update=supplied)
    if site is not None and site not in applied.site_ids:
        raise HTTPException(422, "Choose a selected job site.")
    if site is None and applied != stored:
        await save_preferences(applied, account, session)
    request = SearchRequest(keyword=payload.keyword, **applied.model_dump())
    sites = [site] if site is not None else applied.site_ids
    outcomes = await gather(*(site_matches(selected, request) for selected in sites))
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
