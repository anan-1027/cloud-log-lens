"""Database engine, session management and schema initialisation.

A single SQLAlchemy engine serves both SQLite (local development and tests)
and PostgreSQL (Render + Supabase). The connection string is read from the
``DATABASE_URL`` environment variable and defaults to a local SQLite file.

All timestamps are stored as naive UTC datetimes so that SQLite and
PostgreSQL behave identically.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Generator

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from backend.config import settings


def normalise_database_url(url: str) -> str:
    """Rewrite legacy ``postgres://`` URLs to ``postgresql://``.

    Render and Supabase historically emit ``postgres://`` which SQLAlchemy 2.x
    rejects, so normalise the scheme before creating the engine.
    """
    if url.startswith("postgres://"):
        return "postgresql://" + url[len("postgres://"):]
    return url


DATABASE_URL = normalise_database_url(settings.database_url)


class Base(DeclarativeBase):
    """Declarative base shared by every ORM model."""


def _build_engine(url: str) -> Engine:
    """Create an engine appropriate for the supplied connection string."""
    connect_args: dict = {}
    if url.startswith("sqlite"):
        # Allow the shared connection to be used across FastAPI worker threads
        # and the simulation background thread.
        connect_args["check_same_thread"] = False
    return create_engine(url, connect_args=connect_args, pool_pre_ping=True, future=True)


engine: Engine = _build_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, expire_on_commit=False)


if DATABASE_URL.startswith("sqlite"):

    @event.listens_for(Engine, "connect")
    def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record) -> None:  # type: ignore[no-untyped-def]
        """SQLite disables foreign keys by default; turn them on per connection."""
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


def configure_database(url: str) -> None:
    """Rebind the process-wide engine/session to a different database.

    Used by the test suite to run every test against an isolated temporary
    SQLite file. Safe to call at startup as well.
    """
    global engine, SessionLocal, DATABASE_URL

    DATABASE_URL = normalise_database_url(url)
    previous_engine = engine
    engine = _build_engine(DATABASE_URL)
    previous_engine.dispose()
    SessionLocal = sessionmaker(
        autocommit=False, autoflush=False, bind=engine, expire_on_commit=False
    )


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency that yields a scoped session and always closes it."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """Create every table defined by the models (automatic initialisation)."""
    from backend import models  # noqa: F401  - imports register the tables

    Base.metadata.create_all(bind=engine)


def utcnow() -> datetime:
    """Return the current UTC time as a naive datetime (the storage convention)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def to_utc(value: datetime) -> datetime:
    """Normalise an incoming datetime to the naive-UTC storage convention."""
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value
