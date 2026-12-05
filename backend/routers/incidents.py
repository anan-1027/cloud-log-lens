"""Incident exploration and lifecycle endpoints."""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from backend import models, schemas
from backend.database import get_db, to_utc, utcnow
from backend.services import incident_detector

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/incidents", tags=["incidents"])

VALID_STATUSES = {"OPEN", "ACKNOWLEDGED", "RESOLVED"}
VALID_SEVERITIES = {"LOW", "MEDIUM", "HIGH", "CRITICAL"}


@router.get("", response_model=schemas.IncidentPage)
def list_incidents(
    db: Session = Depends(get_db),
    severity: Optional[str] = Query(default=None, description="LOW, MEDIUM, HIGH or CRITICAL"),
    incident_status: Optional[str] = Query(default=None, alias="status", description="OPEN, ACKNOWLEDGED or RESOLVED"),
    service: Optional[str] = Query(default=None, description="Affected service name"),
    start: Optional[str] = Query(default=None, description="ISO start timestamp (UTC)"),
    end: Optional[str] = Query(default=None, description="ISO end timestamp (UTC)"),
    simulation_id: Optional[int] = Query(default=None, ge=1),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
) -> schemas.IncidentPage:
    """List incidents with severity, status, service and time filters."""
    filters = []
    if severity:
        value = severity.strip().upper()
        if value not in VALID_SEVERITIES:
            raise HTTPException(status_code=422, detail=f"severity must be one of {sorted(VALID_SEVERITIES)}.")
        filters.append(models.Incident.severity == value)
    if incident_status:
        value = incident_status.strip().upper()
        if value not in VALID_STATUSES:
            raise HTTPException(status_code=422, detail=f"status must be one of {sorted(VALID_STATUSES)}.")
        filters.append(models.Incident.status == value)
    if service:
        filters.append(models.Incident.affected_service == service.strip())
    if simulation_id is not None:
        filters.append(models.Incident.simulation_id == simulation_id)
    if start:
        filters.append(models.Incident.first_seen_at >= _parse_ts(start, "start"))
    if end:
        filters.append(models.Incident.first_seen_at <= _parse_ts(end, "end"))

    total = db.execute(select(func.count(models.Incident.id)).where(*filters)).scalar_one()
    stmt = (
        select(models.Incident)
        .where(*filters)
        .order_by(models.Incident.detected_at.desc(), models.Incident.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    items = list(db.execute(stmt).scalars())
    return schemas.IncidentPage(
        items=[schemas.IncidentOut.model_validate(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/{incident_id}", response_model=schemas.IncidentDetail)
def get_incident(incident_id: int, db: Session = Depends(get_db)) -> schemas.IncidentDetail:
    """Return an incident with supporting logs, traces and alert status."""
    incident = db.execute(
        select(models.Incident)
        .options(
            joinedload(models.Incident.evidence_logs),
            joinedload(models.Incident.alerts),
        )
        .where(models.Incident.id == incident_id)
    ).unique().scalar_one_or_none()
    if incident is None:
        raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found.")

    evidence = sorted(incident.evidence_logs, key=lambda log: log.timestamp, reverse=True)
    trace_ids = sorted({log.trace_id for log in evidence if log.trace_id})

    return schemas.IncidentDetail(
        **schemas.IncidentOut.model_validate(incident).model_dump(),
        supporting_logs=evidence[:100],
        related_trace_ids=trace_ids[:50],
        suggested_actions=incident_detector.suggested_actions(incident.category),
        alerts=list(incident.alerts),
    )


@router.patch("/{incident_id}", response_model=schemas.IncidentOut)
def update_incident(
    incident_id: int,
    payload: schemas.IncidentPatch,
    db: Session = Depends(get_db),
) -> models.Incident:
    """Move an incident between OPEN, ACKNOWLEDGED and RESOLVED."""
    incident = db.get(models.Incident, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found.")

    new_status = payload.status
    if new_status not in VALID_STATUSES:
        raise HTTPException(status_code=422, detail=f"status must be one of {sorted(VALID_STATUSES)}.")

    now = utcnow()
    incident.status = new_status
    if new_status == "ACKNOWLEDGED" and incident.acknowledged_at is None:
        incident.acknowledged_at = now
    elif new_status == "RESOLVED":
        incident.resolved_at = incident.resolved_at or now
    elif new_status == "OPEN":
        # Re-opening clears the resolution marker.
        incident.resolved_at = None

    db.commit()
    db.refresh(incident)
    logger.info("Incident %s -> %s", incident_id, new_status)
    return incident


@router.get("/{incident_id}/timeline", response_model=schemas.TimelineOut)
def incident_timeline(incident_id: int, db: Session = Depends(get_db)) -> schemas.TimelineOut:
    """Return the ordered event sequence for an incident."""
    incident = db.get(models.Incident, incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found.")

    events: list[schemas.TimelineEvent] = [
        schemas.TimelineEvent(
            timestamp=incident.first_seen_at,
            event_type="FIRST_SEEN",
            description=f"Earliest related event recorded for {incident.affected_service}.",
        ),
        schemas.TimelineEvent(
            timestamp=incident.detected_at,
            event_type="DETECTED",
            description=(
                f"Detected by {incident.detection_method}: {incident.description}"
            ),
        ),
    ]

    for alert in sorted(incident.alerts, key=lambda item: item.id):
        events.append(
            schemas.TimelineEvent(
                timestamp=alert.sent_at or incident.detected_at,
                event_type=f"ALERT_{alert.notification_status}",
                description=(
                    f"Discord notification {alert.notification_status.lower()}"
                    + (f" - {alert.error_message}" if alert.error_message else "")
                ),
            )
        )

    if incident.acknowledged_at:
        events.append(
            schemas.TimelineEvent(
                timestamp=incident.acknowledged_at,
                event_type="ACKNOWLEDGED",
                description="Incident acknowledged by an operator.",
            )
        )

    if incident.resolved_at:
        events.append(
            schemas.TimelineEvent(
                timestamp=incident.resolved_at,
                event_type="RESOLVED",
                description="Incident resolved.",
            )
        )

    evidence = sorted(incident.evidence_logs, key=lambda log: log.timestamp)
    for log in evidence[:100]:
        events.append(
            schemas.TimelineEvent(
                timestamp=log.timestamp,
                event_type="LOG_EVIDENCE",
                description=f"[{log.log_level}] {log.service_name}: {log.message}",
                log_id=log.id,
            )
        )

    events.sort(key=lambda event: (event.timestamp, event.event_type))
    return schemas.TimelineOut(incident_id=incident_id, events=events)


def _parse_ts(value: str, field_name: str):
    """Parse a client supplied timestamp and normalise it to naive UTC."""
    from datetime import datetime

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
