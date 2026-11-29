"""Search the current feed and refresh listing metadata in one transaction."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_session
from app.models import Vacancy
from app.scraper.arbeitnow import BoardError, SearchRequest, SearchResults, search_board

router = APIRouter(tags=["search"])


@router.post("/search", response_model=SearchResults)
async def search(payload: SearchRequest, session: Annotated[AsyncSession, Depends(get_session)]) -> SearchResults:
    try:
        matches = await search_board(payload)
    except BoardError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error
    if matches.results:
        statement = insert(Vacancy).values([
            {"url": row.url, "title": row.title, "company": row.company or ""}
            for row in matches.results
        ])
        await session.execute(statement.on_conflict_do_update(
            index_elements=[Vacancy.url],
            set_={"title": statement.excluded.title, "company": statement.excluded.company},
        ))
        await session.commit()
    return matches
