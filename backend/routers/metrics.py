"""Metrics and aggregate reporting endpoints."""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from backend.database import get_db, to_utc
from backend.services import metrics_calculator

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/metrics", tags=["metrics"])


@router.get("/overview", response_model=None)
def get_overview(db: Session = Depends(get_db)):
    """Total logs, level counts, incident counters and service health."""
    return metrics_calculator.overview(db)


@router.get("/timeline", response_model=None)
def get_timeline(
    db: Session = Depends(get_db),
    start: Optional[str] = Query(default=None, description="ISO start timestamp (UTC)"),
    end: Optional[str] = Query(default=None, description="ISO end timestamp (UTC)"),
):
    """Time-series of log and error counts with an automatic granularity."""
    start_dt = _parse(start, "start") if start else None
    end_dt = _parse(end, "end") if end else None
    points, granularity = metrics_calculator.timeline(db, start_dt, end_dt)
    return {"points": points, "granularity": granularity}


@router.get("/services", response_model=None)
def get_services(db: Session = Depends(get_db)):
    """Service-wise statistics and health labels."""
    return metrics_calculator.services(db)


@router.get("/experiments", response_model=None)
def get_experiments(db: Session = Depends(get_db)):
    """Aggregated simulation performance (MTTD, MTTR, detection rate)."""
    return metrics_calculator.experiments(db)


def _parse(value: str, field_name: str):
    """Parse an ISO timestamp query parameter into naive UTC."""
    from datetime import datetime

    from fastapi import HTTPException

    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Invalid {field_name} timestamp '{value}'. "
                "Use ISO-8601, e.g. 2026-01-01T00:00:00Z"
            ),
        )
    return to_utc(parsed)
