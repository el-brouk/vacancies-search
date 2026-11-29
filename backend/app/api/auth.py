"""First-run local account setup and revocable twelve-hour browser sessions."""

import asyncio
import hashlib
import secrets
from datetime import datetime, timedelta
from time import time
from typing import Annotated
from unicodedata import normalize

from fastapi import APIRouter, Cookie, Depends, HTTPException, Response
from pydantic import BaseModel, SecretStr, StringConstraints
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_session
from app.models import LocalAccount
from app.scraper.search import SearchPreferences

router = APIRouter(prefix="/auth", tags=["auth"])
Database = Annotated[AsyncSession, Depends(get_session)]
CookieToken = Annotated[str | None, Cookie(alias="vacancies_session")]
MAX_FAILED_LOGINS = 3
LIFETIME = 12 * 3600


class Credentials(BaseModel):
    username: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
    password: SecretStr


class AuthStatus(BaseModel):
    setup_required: bool
    signed_in: bool


def password_digest(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 600_000).hex()


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def valid_session(account: LocalAccount | None, token: str | None) -> bool:
    return bool(account and account.username and token and account.session_digest and account.expires_at > time()
                and secrets.compare_digest(account.session_digest, token_digest(token)))


async def require_account(session: Database, vacancies_session: CookieToken = None) -> LocalAccount:
    account = await session.get(LocalAccount, 1)
    if account is None or not valid_session(account, vacancies_session):
        raise HTTPException(401, "Sign in to continue.")
    return account


Account = Annotated[LocalAccount, Depends(require_account)]


@router.get("/status")
async def status(session: Database, vacancies_session: CookieToken = None) -> AuthStatus:
    account = await session.get(LocalAccount, 1)
    return AuthStatus(setup_required=account is None or account.username is None,
                      signed_in=valid_session(account, vacancies_session))


async def sign_in(account: LocalAccount, session: Database, response: Response) -> AuthStatus:
    token = secrets.token_urlsafe(32)
    account.session_digest = token_digest(token)
    account.expires_at = int(time()) + LIFETIME
    await session.commit()
    response.set_cookie("vacancies_session", token, max_age=LIFETIME, httponly=True,
                        samesite="strict", path="/api")
    return AuthStatus(setup_required=False, signed_in=True)


async def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = await asyncio.to_thread(password_digest, password, salt)
    return f"{salt}:{digest}"


@router.post("/setup", status_code=201)
async def setup(credentials: Credentials, session: Database, response: Response) -> AuthStatus:
    password = normalize("NFC", credentials.password.get_secret_value())
    if len(password) != 4:
        raise HTTPException(422, "Choose a password of exactly four characters.")
    await session.execute(text("BEGIN IMMEDIATE"))
    account = await session.get(LocalAccount, 1)
    if account is not None:
        if account.username is not None:
            raise HTTPException(409, "This app already has an account. Sign in.")
        await session.delete(account)
        await session.flush()
    created = LocalAccount(id=1, username=credentials.username.casefold(), password_hash=await hash_password(password),
                           search_preferences=SearchPreferences().model_dump())
    session.add(created)
    return await sign_in(created, session, response)


def daily_limit(remaining: int) -> HTTPException:
    return HTTPException(429, "Daily sign-in limit reached. Try again after local midnight.",
                         headers={"Retry-After": str(remaining)})


@router.post("/login")
async def login(credentials: Credentials, session: Database, response: Response) -> AuthStatus:
    # Keep verification and the daily counter atomic across API workers.
    await session.execute(text("BEGIN IMMEDIATE"))
    account = await session.get(LocalAccount, 1)
    if account is None or account.username is None:
        raise HTTPException(401, "Incorrect credentials.")
    now = int(time())
    if account.login_retry_at <= now:
        tomorrow = datetime.fromtimestamp(now).date() + timedelta(days=1)
        account.login_retry_at = int(datetime.combine(tomorrow, datetime.min.time()).timestamp())
        account.failed_logins = 0
    remaining = account.login_retry_at - now
    if account.failed_logins >= MAX_FAILED_LOGINS:
        raise daily_limit(remaining)
    salt, expected = account.password_hash.split(":")
    password = normalize("NFC", credentials.password.get_secret_value())
    if len(password) <= 128:
        digest = await asyncio.to_thread(password_digest, password, salt)
        if secrets.compare_digest(digest, expected) and credentials.username.casefold() == account.username:
            return await sign_in(account, session, response)
    account.failed_logins += 1
    await session.commit()
    if account.failed_logins >= MAX_FAILED_LOGINS:
        raise daily_limit(remaining)
    raise HTTPException(401, "Incorrect credentials.")


@router.post("/logout", status_code=204)
async def logout(account: Account, session: Database, response: Response) -> None:
    account.session_digest = None
    account.expires_at = 0
    await session.commit()
    response.delete_cookie("vacancies_session", path="/api", httponly=True, samesite="strict")
