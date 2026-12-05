"""CloudLog Lens backend application.

FastAPI entry point. Run locally with::

    uvicorn backend.main:app --reload
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from backend import database
from backend.config import settings
from backend.routers import incidents, logs, metrics, simulations
from backend.services import simulation_manager

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)
logger = logging.getLogger("cloudlog_lens")


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Create the schema automatically on startup (no manual migration step)."""
    logger.info("Initialising database schema ...")
    database.init_db()
    logger.info(
        "CloudLog Lens %s ready (environment=%s)",
        settings.app_version,
        settings.environment,
    )
    yield
    logger.info("Shutting down CloudLog Lens backend")


app = FastAPI(
    title="CloudLog Lens API",
    description=(
        "Cloud application monitoring and failure simulation & recovery platform. "
        "Simulate. Detect. Investigate. Recover."
    ),
    version=settings.app_version,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(logs.router)
app.include_router(incidents.router)
app.include_router(simulations.router)
app.include_router(metrics.router)


@app.get("/health", tags=["health"])
def health() -> dict:
    """Liveness probe: status, database connectivity and version."""
    database_state = "disconnected"
    try:
        with database.engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        database_state = "connected"
    except Exception as exc:  # pragma: no cover - exercised only when DB is down
        logger.warning("Health check could not reach the database: %s", type(exc).__name__)

    return {
        "status": "ok" if database_state == "connected" else "degraded",
        "database": database_state,
        "version": settings.app_version,
        "environment": settings.environment,
    }


@app.get("/", include_in_schema=False)
def root() -> dict:
    """Small friendly entry point that points at the documentation."""
    return {
        "name": "CloudLog Lens API",
        "tagline": "Simulate. Detect. Investigate. Recover.",
        "docs": "/docs",
        "health": "/health",
    }


@app.exception_handler(simulation_manager.SimulationError)
async def simulation_error_handler(_request: Request, exc: simulation_manager.SimulationError):
    """Map domain simulation errors onto their HTTP status codes."""
    from fastapi.responses import JSONResponse

    return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})
