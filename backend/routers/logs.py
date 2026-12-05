"""Log ingestion and search endpoints."""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend import models, schemas
from backend.config import settings
from backend.database import get_db, to_utc
from backend.security import require_api_key
from backend.services import log_processor

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/logs",
    tags=["logs"],
    dependencies=[Depends(require_api_key)],
)

VALID_LEVELS = {"INFO", "WARN", "ERROR"}


@router.post("", response_model=schemas.LogOut, status_code=status.HTTP_201_CREATED)
def create_log(record: schemas.LogCreate, db: Session = Depends(get_db)) -> models.Log:
    """Ingest a single log record and run detection over it."""
    result = log_processor.ingest_logs(db, [record])
    if not result.logs:
        raise HTTPException(status_code=400, detail="Log record could not be stored.")
    return result.logs[0]


@router.post("/batch", response_model=schemas.LogBatchOut, status_code=status.HTTP_201_CREATED)
def create_log_batch(
    payload: schemas.LogBatchIn, db: Session = Depends(get_db)
) -> schemas.LogBatchOut:
    """Ingest up to :data:`MAX_BATCH_SIZE` log records in one request."""
    if len(payload.logs) > settings.max_batch_size:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"Batch size exceeds the limit of {settings.max_batch_size} records.",
        )
    result = log_processor.ingest_logs(db, payload.logs)
    return schemas.LogBatchOut(
        inserted=len(result.logs),
        incidents_detected=[incident.id for incident in result.incidents],
    )


@router.get("", response_model=schemas.LogPage)
def list_logs(
    db: Session = Depends(get_db),
    service: Optional[str] = Query(default=None, description="Filter by service name"),
    log_level: Optional[str] = Query(default=None, description="INFO, WARN or ERROR"),
    start: Optional[str] = Query(default=None, description="ISO start timestamp (UTC)"),
    end: Optional[str] = Query(default=None, description="ISO end timestamp (UTC)"),
    request_id: Optional[str] = Query(default=None, max_length=64),
    trace_id: Optional[str] = Query(default=None, max_length=64),
    simulation_id: Optional[int] = Query(default=None, ge=1),
    search: Optional[str] = Query(default=None, max_length=200, description="Text search"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
) -> schemas.LogPage:
    """Search logs with combined filters, newest first."""
    filters = []

    if service:
        filters.append(models.Log.service_name == service.strip())
    if log_level:
        level = log_level.strip().upper()
        if level not in VALID_LEVELS:
            raise HTTPException(
                status_code=422,
                detail=f"log_level must be one of {sorted(VALID_LEVELS)}.",
            )
        filters.append(models.Log.log_level == level)
    if request_id:
        filters.append(models.Log.request_id == request_id.strip())
    if trace_id:
        filters.append(models.Log.trace_id == trace_id.strip())
    if simulation_id is not None:
        filters.append(models.Log.simulation_id == simulation_id)
    if search:
        filters.append(models.Log.message.ilike(f"%{search.strip()}%"))
    if start:
        filters.append(models.Log.timestamp >= _parse_ts(start, "start"))
    if end:
        filters.append(models.Log.timestamp <= _parse_ts(end, "end"))

    total = db.execute(select(func.count(models.Log.id)).where(*filters)).scalar_one()
    stmt = (
        select(models.Log)
        .where(*filters)
        .order_by(models.Log.timestamp.desc(), models.Log.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    items = list(db.execute(stmt).scalars())
    return schemas.LogPage(items=items, total=total, page=page, page_size=page_size)


@router.get("/{log_id}", response_model=schemas.LogOut)
def get_log(log_id: int, db: Session = Depends(get_db)) -> models.Log:
    """Return one stored log record."""
    log = db.get(models.Log, log_id)
    if log is None:
        raise HTTPException(status_code=404, detail=f"Log {log_id} not found.")
    return log


def _parse_ts(value: str, field_name: str):
    """Parse a client supplied timestamp and normalise it to naive UTC."""
    from datetime import datetime

    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid {field_name} timestamp '{value}'. Use ISO-8601, e.g. 2026-01-01T00:00:00Z",
        )
    return to_utc(parsed)
