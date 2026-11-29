"""First-run local account setup and revocable twelve-hour browser sessions."""

import asyncio
import hashlib
import secrets
from time import time
from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, HTTPException, Response
from pydantic import BaseModel, SecretStr
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_session
from app.models import LocalAccount
from app.scraper.search import SearchPreferences

router = APIRouter(prefix="/auth", tags=["auth"])
Database = Annotated[AsyncSession, Depends(get_session)]
CookieToken = Annotated[str | None, Cookie(alias="vacancies_session")]
LIFETIME = 12 * 3600


class Credentials(BaseModel):
    password: SecretStr


class AuthStatus(BaseModel):
    setup_required: bool
    signed_in: bool


def password_digest(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 600_000).hex()


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def valid_session(account: LocalAccount | None, token: str | None) -> bool:
    return bool(account and token and account.session_digest and account.expires_at > time()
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
    return AuthStatus(setup_required=account is None, signed_in=valid_session(account, vacancies_session))


async def sign_in(account: LocalAccount, session: Database, response: Response) -> AuthStatus:
    token = secrets.token_urlsafe(32)
    account.session_digest = token_digest(token)
    account.expires_at = int(time()) + LIFETIME
    await session.commit()
    response.set_cookie("vacancies_session", token, max_age=LIFETIME, httponly=True,
                        samesite="strict", path="/api")
    return AuthStatus(setup_required=False, signed_in=True)


@router.post("/setup", status_code=201)
async def setup(credentials: Credentials, session: Database, response: Response) -> AuthStatus:
    password = credentials.password.get_secret_value()
    if len(password) != 4:
        raise HTTPException(422, "Choose a password of exactly 4 characters.")
    salt = secrets.token_hex(16)
    digest = await asyncio.to_thread(password_digest, password, salt)
    statement = insert(LocalAccount).values(id=1, password_hash=f"{salt}:{digest}",
                                            search_preferences=SearchPreferences().model_dump())
    created = await session.scalar(statement.on_conflict_do_nothing().returning(LocalAccount))
    if created is None:
        raise HTTPException(409, "This app already has an account. Sign in.")
    return await sign_in(created, session, response)


@router.post("/login")
async def login(credentials: Credentials, session: Database, response: Response) -> AuthStatus:
    account = await session.get(LocalAccount, 1)
    password = credentials.password.get_secret_value()
    if not account or len(password) > 256:
        raise HTTPException(401, "Incorrect password.")
    salt, expected = account.password_hash.split(":")
    digest = await asyncio.to_thread(password_digest, password, salt)
    if not secrets.compare_digest(digest, expected):
        raise HTTPException(401, "Incorrect password.")
    return await sign_in(account, session, response)


@router.post("/logout", status_code=204)
async def logout(account: Account, session: Database, response: Response) -> None:
    account.session_digest = None
    account.expires_at = 0
    await session.commit()
    response.delete_cookie("vacancies_session", path="/api", httponly=True, samesite="strict")
