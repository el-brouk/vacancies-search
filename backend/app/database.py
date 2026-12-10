"""Async SQLite engine and session dependency."""

from collections.abc import AsyncIterator

from sqlalchemy import inspect, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlmodel import SQLModel

from app.config import get_settings

settings = get_settings()
if settings.resolved_database_url.startswith("sqlite"):
    settings.data_dir.mkdir(parents=True, exist_ok=True)

engine = create_async_engine(settings.resolved_database_url, echo=False)
async_session_factory = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def create_db_and_tables() -> None:
    """Create missing tables and upgrade pre-login vacancy rows in place."""
    # Import registers all SQLModel table classes in metadata.
    from app.models import LocalAccount
    from app.job_sites import BOARDS

    async with engine.begin() as connection:
        await connection.exec_driver_sql("BEGIN IMMEDIATE")
        await connection.run_sync(SQLModel.metadata.create_all)
        account_columns = await connection.run_sync(lambda conn: inspect(conn).get_columns("localaccount"))
        existing = {column["name"] for column in account_columns}
        for column in ("failed_logins", "login_retry_at"):
            if column not in existing:
                await connection.exec_driver_sql(f"ALTER TABLE localaccount ADD COLUMN {column} INTEGER NOT NULL DEFAULT 0")
        if "username" not in existing:
            await connection.exec_driver_sql("ALTER TABLE localaccount ADD COLUMN username VARCHAR")
        accounts = await connection.execute(select(LocalAccount.id, LocalAccount.search_preferences))
        hosts = {board.id: host for host, board in BOARDS.items()}
        for account_id, preferences in accounts:
            if "saved_sites" not in preferences:
                # Before site selection existed, keyword search always used Arbeitnow.
                selection = preferences.pop("site_ids", ["arbeitnow"])
                preferences["saved_sites"] = [{"hostname": hosts[site], "enabled": True} for site in selection]
                await connection.execute(update(LocalAccount).where(LocalAccount.id == account_id)
                                         .values(search_preferences=preferences))
        columns = await connection.run_sync(lambda conn: inspect(conn).get_columns("vacancy"))
        if not any(column["name"] == "board_identity" for column in columns):
            await connection.exec_driver_sql("ALTER TABLE vacancy ADD COLUMN board_identity VARCHAR")
            await connection.exec_driver_sql("CREATE UNIQUE INDEX uq_vacancy_board_identity ON vacancy(board_identity)")


async def get_session() -> AsyncIterator[AsyncSession]:
    """Yield one database session per request."""
    async with async_session_factory() as session:
        yield session
