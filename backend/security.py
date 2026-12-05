"""Optional API-key protection for sensitive endpoints.

When ``INGEST_API_KEY`` is empty the check is disabled entirely, which keeps
local development and the test suite frictionless. When it is set, log
ingestion and simulation control endpoints require a matching ``X-API-Key``
header.
"""
from __future__ import annotations

import secrets
from typing import Optional

from fastapi import Header, HTTPException, status

from backend.config import settings


async def require_api_key(
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
) -> None:
    """FastAPI dependency enforcing the optional ingestion API key."""
    expected = settings.ingest_api_key
    if not expected:
        # Authentication disabled - no key configured.
        return
    if not x_api_key or not secrets.compare_digest(x_api_key, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid X-API-Key header.",
        )
