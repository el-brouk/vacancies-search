"""Signed-in filter preferences and explicit edits to the account's saved sites."""

from time import time

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from app.api.auth import Account, Database
from app.job_sites import BOARDS, SavedSite, SearchPreferences, SiteDetails, describe_site, parse_site_entry
from app.site_discovery import check_site
from app.scraper.network import UnsafeDestination
from app.scraper.search import SearchFilters

router = APIRouter(tags=["preferences"])


async def preferences_for_edit(account: Account, session: Database) -> SearchPreferences:
    # Serialize short JSON read/modify/write transactions across tabs and API workers.
    await session.execute(text("BEGIN IMMEDIATE"))
    await session.refresh(account, ["search_preferences"])
    return SearchPreferences.model_validate(account.search_preferences)


async def persist(preferences: SearchPreferences, account: Account, session: Database) -> None:
    account.search_preferences = preferences.model_dump()
    await session.commit()


@router.get("/preferences")
async def preferences(account: Account) -> SearchFilters:
    stored = SearchPreferences.model_validate(account.search_preferences)
    return SearchFilters.model_validate(stored.model_dump(exclude={"saved_sites"}))


@router.put("/preferences")
async def save_filters(payload: SearchFilters, account: Account, session: Database) -> SearchFilters:
    stored = await preferences_for_edit(account, session)
    await persist(stored.model_copy(update=payload.model_dump()), account, session)
    return payload


def describe_sites(stored: SearchPreferences, account: Account) -> list[SiteDetails]:
    return [describe_site(site, account) for site in stored.saved_sites]


@router.get("/my-sites")
async def my_sites(account: Account) -> list[SiteDetails]:
    return describe_sites(SearchPreferences.model_validate(account.search_preferences), account)


class SiteEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entry: str = Field(max_length=2048)


class SiteSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool


@router.post("/my-sites")
async def add_site(payload: SiteEntry, account: Account, session: Database) -> list[SiteDetails]:
    try:
        host, path = parse_site_entry(payload.entry)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    entry = SavedSite(hostname=host, path=path, enabled=False)
    check = None
    if host not in BOARDS:
        current = SearchPreferences.model_validate(account.search_preferences)
        if any(site.hostname == host and site.check and site.check.retry_at and site.check.retry_at > time()
               for site in current.saved_sites):
            raise HTTPException(429, "The board asked to retry later. Wait before checking this host again.")
        try:
            check = await check_site(host, path)
        except UnsafeDestination as error:
            raise HTTPException(422, str(error)) from None
    stored = await preferences_for_edit(account, session)
    site = next((item for item in stored.saved_sites if item.entry_id == entry.entry_id), None)
    if site is None:
        site = entry
        site.enabled = describe_site(site, account).status == "Ready to search"
        stored.saved_sites.append(site)
    site.check = check
    await persist(stored, account, session)
    return describe_sites(stored, account)


def saved_site(stored: SearchPreferences, entry_id: str) -> SavedSite:
    for site in stored.saved_sites:
        if site.entry_id == entry_id:
            return site
    raise HTTPException(404, "This site is no longer saved. Reload My job sites.")


@router.patch("/my-sites/{entry_id}")
async def select_site(entry_id: str, payload: SiteSelection, account: Account, session: Database) -> list[SiteDetails]:
    stored = await preferences_for_edit(account, session)
    site = saved_site(stored, entry_id)
    details = describe_site(site, account)
    if payload.enabled and details.status != "Ready to search":
        raise HTTPException(422, f"{details.reason} {details.action}")
    site.enabled = payload.enabled
    await persist(stored, account, session)
    return describe_sites(stored, account)


@router.delete("/my-sites/{entry_id}")
async def remove_site(entry_id: str, account: Account, session: Database) -> list[SiteDetails]:
    stored = await preferences_for_edit(account, session)
    stored.saved_sites.remove(saved_site(stored, entry_id))
    await persist(stored, account, session)
    return describe_sites(stored, account)
