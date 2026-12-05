"""Log ingestion pipeline.

Validated log records are persisted and immediately passed to the incident
detection engine so that monitoring behaves like a real streaming pipeline
while staying simple enough for an MVP.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Iterable, Sequence

from sqlalchemy.orm import Session

from backend import models
from backend.database import to_utc, utcnow
from backend.services import incident_detector
from backend.schemas import LogCreate

logger = logging.getLogger(__name__)


@dataclass
class IngestResult:
    """Outcome of one ingestion call."""

    logs: list[models.Log] = field(default_factory=list)
    incidents: list[models.Incident] = field(default_factory=list)


def _to_payload(record: Any) -> dict[str, Any]:
    """Normalise a Pydantic model or a plain dict into a log payload dict."""
    if isinstance(record, LogCreate):
        return record.model_dump()
    if isinstance(record, dict):
        return record
    raise TypeError(f"Unsupported log record type: {type(record)!r}")


def ingest_logs(
    db: Session,
    records: Sequence[Any],
    run_detection: bool = True,
) -> IngestResult:
    """Persist log records and run the detection engine over them.

    Args:
        db: Active SQLAlchemy session.
        records: :class:`LogCreate` models or equivalent dictionaries.
        run_detection: Set to ``False`` to skip rule evaluation (used when
            replaying history).

    Returns:
        The stored rows plus any incidents created by this call.
    """
    if not records:
        return IngestResult()

    rows: list[models.Log] = []
    for record in records:
        payload = _to_payload(record)
        timestamp = payload.get("timestamp")
        if not isinstance(timestamp, datetime):
            timestamp = utcnow()
        rows.append(
            models.Log(
                timestamp=to_utc(timestamp),
                service_name=str(payload["service_name"])[:100],
                log_level=str(payload.get("log_level", "INFO")).upper()[:10],
                message=str(payload["message"])[:4000],
                request_id=_optional_str(payload.get("request_id"), 64),
                trace_id=_optional_str(payload.get("trace_id"), 64),
                response_time_ms=payload.get("response_time_ms"),
                environment=str(payload.get("environment", "development"))[:32],
                simulation_id=payload.get("simulation_id"),
                metadata_json=payload.get("metadata_json"),
            )
        )

    db.add_all(rows)
    db.flush()

    result = IngestResult(logs=rows)
    if run_detection:
        result.incidents = incident_detector.process_new_logs(db, rows)
    else:
        db.commit()

    logger.debug("Ingested %s log record(s)", len(rows))
    return result


def _optional_str(value: Any, max_length: int) -> str | None:
    """Trim optional identifier fields."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    return text[:max_length]
