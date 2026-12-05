"""Dashboard configuration.

Everything is read from the environment so no secret is ever committed:

* ``API_URL``            - base URL of the CloudLog Lens backend
* ``INGEST_API_KEY``     - optional key for protected endpoints
* ``DASHBOARD_API_TIMEOUT`` - per-request timeout in seconds
"""
from __future__ import annotations

import os
from typing import Optional


def _env(name: str, default: str = "") -> str:
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return default
    return value.strip()


API_URL: str = _env("API_URL", "http://localhost:8000").rstrip("/")
API_KEY: Optional[str] = _env("INGEST_API_KEY", "") or None
API_TIMEOUT: float = float(_env("DASHBOARD_API_TIMEOUT", "20"))

# Refresh interval options offered on the Executive Overview page (seconds).
REFRESH_INTERVALS = {
    "Off": 0,
    "10 seconds": 10,
    "30 seconds": 30,
    "60 seconds": 60,
    "5 minutes": 300,
}

APP_NAME = "CloudLog Lens"
TAGLINE = "Simulate. Detect. Investigate. Recover."
