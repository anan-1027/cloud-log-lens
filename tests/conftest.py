"""Shared pytest fixtures.

Every test runs against its own temporary SQLite file so tests are fully
isolated and never require Discord, PostgreSQL or any network service.
"""
from __future__ import annotations

import dataclasses
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# The backend must have a database URL before it is imported.
os.environ.setdefault("DATABASE_URL", "sqlite:///./cloudlog_pytest_bootstrap.db")

from fastapi.testclient import TestClient  # noqa: E402

from backend import database  # noqa: E402
from backend.config import settings  # noqa: E402
from backend.services import simulation_manager  # noqa: E402

_TUNABLE_FIELDS = [field.name for field in dataclasses.fields(settings)]


@pytest.fixture(autouse=True)
def default_settings():
    """Snapshot every setting and restore it after the test."""
    original = {name: getattr(settings, name) for name in _TUNABLE_FIELDS}
    # Sensible test defaults that keep experiments fast.
    settings.ingest_api_key = ""
    settings.discord_webhook_url = ""
    settings.recovery_observation_seconds = 1.0
    yield
    for name, value in original.items():
        setattr(settings, name, value)


@pytest.fixture()
def db(tmp_path):
    """Isolated SQLite database plus an active session."""
    database.configure_database(f"sqlite:///{tmp_path / 'cloudlog.db'}")
    database.init_db()
    session = database.SessionLocal()
    yield session
    session.close()
    simulation_manager.wait_for_idle(timeout=60)
    database.engine.dispose()


@pytest.fixture()
def client(db):
    """FastAPI test client bound to the isolated database."""
    from backend.main import app

    with TestClient(app) as test_client:
        yield test_client
    simulation_manager.wait_for_idle(timeout=60)


def _make_log(
    service: str = "api-gateway",
    level: str = "INFO",
    message: str = "Request routed to upstream service",
    timestamp=None,
    response_time_ms: float = 120.0,
    request_id: str | None = None,
    trace_id: str | None = None,
    environment: str = "test",
    simulation_id: int | None = None,
) -> dict:
    """Build a valid log payload for the API."""
    if timestamp is None:
        from backend.database import utcnow

        timestamp = utcnow()
    return {
        "timestamp": timestamp.isoformat(),
        "service_name": service,
        "log_level": level,
        "message": message,
        "request_id": request_id,
        "trace_id": trace_id,
        "response_time_ms": response_time_ms,
        "environment": environment,
        "simulation_id": simulation_id,
    }


@pytest.fixture()
def make_log():
    """Factory fixture returning :func:`_make_log`."""
    return _make_log
