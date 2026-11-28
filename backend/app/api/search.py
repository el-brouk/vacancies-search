"""Search the current feed and refresh listing metadata in one transaction."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_session
from app.models import Vacancy
from app.scraper.arbeitnow import BoardError, SearchResults, search_board

router = APIRouter(tags=["search"])


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    keyword: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


@router.post("/search", response_model=SearchResults)
async def search(payload: SearchRequest, session: Annotated[AsyncSession, Depends(get_session)]) -> SearchResults:
    try:
        matches = await search_board(payload.keyword)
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
