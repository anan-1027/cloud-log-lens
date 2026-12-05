"""Rule based incident detection engine.

Five configurable rules are evaluated whenever new logs are ingested:

===========================  =========================================
Condition                    Detection
===========================  =========================================
> 10 errors in 60 s          ``ERROR_SPIKE``
> 1000 ms response time      ``HIGH_LATENCY``
> 5 auth failures in 30 s    ``AUTH_FAILURE``
repeated DB timeout msgs     ``DB_FAILURE``
errors sharing one trace ID  ``TRACE_CORRELATED``
===========================  =========================================

Related events are grouped into a single incident using service name, failure
category, time window and simulation ID so repeated logs never create
duplicate incidents. Alerts are only dispatched when an incident is created.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import models
from backend.config import settings
from backend.database import utcnow
from backend.services import alert_manager
from simulator.scenarios import (
    CATEGORY_AUTH_FAILURE,
    CATEGORY_DB_FAILURE,
    CATEGORY_ERROR_SPIKE,
    CATEGORY_HIGH_LATENCY,
    CATEGORY_TRACE_CORRELATED,
)

logger = logging.getLogger(__name__)

APP_ERROR_CATEGORY = "APP_ERROR"

# Keyword tables used to classify error messages. Order matters: the database
# check runs first so "database connection refused" is not mistaken for a
# service-communication failure.
_DB_KEYWORDS = ("database", "db connection", "connection pool", "sql", "persistence")
_AUTH_KEYWORDS = (
    "authentication",
    "invalid credential",
    "credential check",
    "login attempt",
    "credential",
)
_COMM_KEYWORDS = (
    "connection refused",
    "request timeout",
    "timed out",
    "service call failed",
    "inbound request",
    "call from",
)
_APP_KEYWORDS = ("http 500", "status 500", "unhandled", "exception", "upstream returned")

SEVERITY_BY_CATEGORY = {
    CATEGORY_ERROR_SPIKE: "CRITICAL",
    CATEGORY_HIGH_LATENCY: "HIGH",
    CATEGORY_AUTH_FAILURE: "HIGH",
    CATEGORY_DB_FAILURE: "CRITICAL",
    CATEGORY_TRACE_CORRELATED: "HIGH",
    APP_ERROR_CATEGORY: "MEDIUM",
}

TITLE_BY_CATEGORY = {
    CATEGORY_ERROR_SPIKE: "Error spike detected on {service}",
    CATEGORY_HIGH_LATENCY: "High latency detected on {service}",
    CATEGORY_AUTH_FAILURE: "Authentication failure burst on {service}",
    CATEGORY_DB_FAILURE: "Database failure suspected on {service}",
    CATEGORY_TRACE_CORRELATED: "Correlated trace failures involving {service}",
    APP_ERROR_CATEGORY: "Application errors on {service}",
}

DETECTION_METHOD_BY_CATEGORY = {
    CATEGORY_ERROR_SPIKE: "rule:error_spike",
    CATEGORY_HIGH_LATENCY: "rule:high_latency",
    CATEGORY_AUTH_FAILURE: "rule:auth_anomaly",
    CATEGORY_DB_FAILURE: "rule:database_failure",
    CATEGORY_TRACE_CORRELATED: "rule:trace_correlation",
    APP_ERROR_CATEGORY: "rule:error_rate",
}

PROBABLE_CAUSE_BY_CATEGORY = {
    CATEGORY_ERROR_SPIKE: (
        "Probable cause: an abnormal number of ERROR logs were produced by {service} "
        "inside the configured window. The counts are correlated evidence only - the "
        "true root cause is not guaranteed."
    ),
    CATEGORY_HIGH_LATENCY: (
        "Probable cause: {service} repeatedly exceeded the configured response-time "
        "threshold. Latency evidence is correlated, not a confirmed root cause."
    ),
    CATEGORY_AUTH_FAILURE: (
        "Probable cause: repeated synthetic authentication rejections on {service}. "
        "Correlated log evidence only; no real credentials are involved."
    ),
    CATEGORY_DB_FAILURE: (
        "Probable cause: {service} repeatedly reported database connectivity problems. "
        "Correlated log evidence only - the database itself was not modified."
    ),
    CATEGORY_TRACE_CORRELATED: (
        "Probable cause: multiple services failed inside shared distributed traces, "
        "suggesting a communication breakdown involving {service}. Correlation only."
    ),
    APP_ERROR_CATEGORY: (
        "Probable cause: application-level exceptions on {service}. Correlated evidence only."
    ),
}

SUGGESTED_ACTIONS = {
    CATEGORY_ERROR_SPIKE: [
        "Inspect the most recent ERROR logs for the failing service.",
        "Check recent deployments or configuration changes for the target service.",
        "Review downstream dependency health before scaling the service.",
        "Compare the incident window against the experiment timeline.",
    ],
    CATEGORY_HIGH_LATENCY: [
        "Review the slowest requests and their response-time distribution.",
        "Check database and upstream dependency latency during the window.",
        "Inspect connection pool saturation and thread utilisation.",
        "Consider circuit-breaker or caching improvements.",
    ],
    CATEGORY_AUTH_FAILURE: [
        "Review the synthetic identity failures grouped into this incident.",
        "Check token issuance and validation paths on the auth service.",
        "Confirm rate limiting is active for the failing endpoint.",
        "Verify clock skew between token issuer and validator.",
    ],
    CATEGORY_DB_FAILURE: [
        "Inspect connection pool metrics for the affected service.",
        "Review database timeout messages grouped into this incident.",
        "Check for long-running or blocked queries during the window.",
        "Verify retry and circuit-breaker configuration.",
    ],
    CATEGORY_TRACE_CORRELATED: [
        "Open one representative trace and follow the failing hops.",
        "Check network policy and DNS resolution between the services.",
        "Confirm both services agree on timeouts and retries.",
        "Look for a shared dependency failing across the traces.",
    ],
    APP_ERROR_CATEGORY: [
        "Read the grouped exception messages for a common stack trace.",
        "Check recent code changes for the affected service.",
        "Review input payloads during the incident window.",
    ],
}

#: Maximum evidence logs attached to a single incident.
MAX_EVIDENCE_LOGS = 200


def classify_message(message: str) -> Optional[str]:
    """Classify a log message into a failure category.

    Returns ``None`` when the message does not match any known failure
    signature (normal traffic and latency warnings fall into this bucket).
    """
    lowered = message.lower()
    for keywords, category in (
        (_DB_KEYWORDS, CATEGORY_DB_FAILURE),
        (_AUTH_KEYWORDS, CATEGORY_AUTH_FAILURE),
        (_COMM_KEYWORDS, CATEGORY_TRACE_CORRELATED),
        (_APP_KEYWORDS, APP_ERROR_CATEGORY),
    ):
        if any(keyword in lowered for keyword in keywords):
            return category
    return None


@dataclass
class Detection:
    """A rule firing, before it is grouped into an incident."""

    category: str
    service_name: str
    count: int
    evidence: list[models.Log] = field(default_factory=list)
    window_seconds: int = 60
    summary: str = ""


def _window_logs(
    db: Session, service: str, level: Optional[str], since: datetime, until: datetime
) -> list[models.Log]:
    """Fetch logs for a service inside a window, newest first, capped.

    ``level`` may be ``None`` to include every level.
    """
    stmt = select(models.Log).where(
        models.Log.service_name == service,
        models.Log.timestamp >= since,
        models.Log.timestamp <= until,
    )
    if level:
        stmt = stmt.where(models.Log.log_level == level)
    stmt = stmt.order_by(models.Log.timestamp.desc()).limit(MAX_EVIDENCE_LOGS)
    return list(db.execute(stmt).scalars())


def _evaluate_rules(db: Session, new_logs: Sequence[models.Log], now: datetime) -> list[Detection]:
    """Run every configured rule against the database state."""
    detections: list[Detection] = []
    services = sorted({log.service_name for log in new_logs})

    # --- Rule 1: error spike --------------------------------------------
    spike_window = timedelta(seconds=settings.error_spike_window_seconds)
    spike_since = now - spike_window
    for service in services:
        evidence = _window_logs(db, service, "ERROR", spike_since, now)
        if len(evidence) > settings.error_spike_threshold:
            detections.append(
                Detection(
                    category=CATEGORY_ERROR_SPIKE,
                    service_name=service,
                    count=len(evidence),
                    evidence=evidence,
                    window_seconds=settings.error_spike_window_seconds,
                    summary=(
                        f"{len(evidence)} ERROR logs in "
                        f"{settings.error_spike_window_seconds}s "
                        f"(threshold {settings.error_spike_threshold})"
                    ),
                )
            )

    # --- Rule 2: high latency -------------------------------------------
    latency_since = now - timedelta(seconds=settings.latency_window_seconds)
    for service in services:
        stmt = (
            select(models.Log)
            .where(
                models.Log.service_name == service,
                models.Log.response_time_ms > settings.high_latency_threshold_ms,
                models.Log.timestamp >= latency_since,
                models.Log.timestamp <= now,
            )
            .order_by(models.Log.timestamp.desc())
            .limit(MAX_EVIDENCE_LOGS)
        )
        evidence = list(db.execute(stmt).scalars())
        if len(evidence) >= settings.latency_breach_threshold:
            detections.append(
                Detection(
                    category=CATEGORY_HIGH_LATENCY,
                    service_name=service,
                    count=len(evidence),
                    evidence=evidence,
                    window_seconds=settings.latency_window_seconds,
                    summary=(
                        f"{len(evidence)} requests above "
                        f"{int(settings.high_latency_threshold_ms)} ms in "
                        f"{settings.latency_window_seconds}s "
                        f"(threshold {settings.latency_breach_threshold})"
                    ),
                )
            )

    # --- Rules 3 & 4: message-based classifications -----------------------
    for service in services:
        db_since = now - timedelta(seconds=settings.db_failure_window_seconds)
        # Database trouble is signalled by both ERROR and WARN messages, so the
        # level filter is deliberately not applied here.
        db_evidence = [
            log
            for log in _window_logs(db, service, None, db_since, now)
            if classify_message(log.message) == CATEGORY_DB_FAILURE
        ]
        if len(db_evidence) >= settings.db_failure_threshold:
            detections.append(
                Detection(
                    category=CATEGORY_DB_FAILURE,
                    service_name=service,
                    count=len(db_evidence),
                    evidence=db_evidence,
                    window_seconds=settings.db_failure_window_seconds,
                    summary=(
                        f"{len(db_evidence)} database failure messages in "
                        f"{settings.db_failure_window_seconds}s "
                        f"(threshold {settings.db_failure_threshold})"
                    ),
                )
            )

        auth_since = now - timedelta(seconds=settings.auth_failure_window_seconds)
        auth_evidence = [
            log
            for log in _window_logs(db, service, "ERROR", auth_since, now)
            if classify_message(log.message) == CATEGORY_AUTH_FAILURE
        ]
        if len(auth_evidence) > settings.auth_failure_threshold:
            detections.append(
                Detection(
                    category=CATEGORY_AUTH_FAILURE,
                    service_name=service,
                    count=len(auth_evidence),
                    evidence=auth_evidence,
                    window_seconds=settings.auth_failure_window_seconds,
                    summary=(
                        f"{len(auth_evidence)} authentication failures in "
                        f"{settings.auth_failure_window_seconds}s "
                        f"(threshold {settings.auth_failure_threshold})"
                    ),
                )
            )

    # --- Rule 5: correlated trace errors ----------------------------------
    error_logs = [log for log in new_logs if log.log_level == "ERROR" and log.trace_id]
    traces: dict[str, list[models.Log]] = {}
    for log in error_logs:
        traces.setdefault(log.trace_id or "", []).append(log)

    for trace_id, trace_logs in traces.items():
        existing = db.execute(
            select(models.Log).where(
                models.Log.trace_id == trace_id,
                models.Log.log_level == "ERROR",
                models.Log.timestamp <= now,
            )
        ).scalars().all()
        all_errors = {log.id: log for log in list(existing) + trace_logs}
        if len(all_errors) >= settings.trace_error_threshold:
            counts: dict[str, int] = {}
            for log in all_errors.values():
                counts[log.service_name] = counts.get(log.service_name, 0) + 1
            primary_service = max(counts, key=lambda key: counts[key])
            detections.append(
                Detection(
                    category=CATEGORY_TRACE_CORRELATED,
                    service_name=primary_service,
                    count=len(all_errors),
                    evidence=sorted(
                        all_errors.values(), key=lambda item: item.timestamp, reverse=True
                    )[:MAX_EVIDENCE_LOGS],
                    window_seconds=settings.incident_grouping_window_seconds,
                    summary=(
                        f"{len(all_errors)} ERROR logs share trace {trace_id} "
                        f"(threshold {settings.trace_error_threshold})"
                    ),
                )
            )

    return detections


def find_open_incident(
    db: Session,
    service_name: str,
    category: str,
    simulation_id: Optional[int],
    now: datetime,
) -> Optional[models.Incident]:
    """Locate a still-open incident that can absorb more evidence.

    Grouping key = (service, failure category, simulation, inside the
    grouping time window).
    """
    cutoff = now - timedelta(seconds=settings.incident_grouping_window_seconds)
    stmt = select(models.Incident).where(
        models.Incident.affected_service == service_name,
        models.Incident.category == category,
        models.Incident.status != "RESOLVED",
        models.Incident.detected_at >= cutoff,
    )
    if simulation_id is None:
        stmt = stmt.where(models.Incident.simulation_id.is_(None))
    else:
        stmt = stmt.where(models.Incident.simulation_id == simulation_id)
    stmt = stmt.order_by(models.Incident.detected_at.desc()).limit(1)
    return db.execute(stmt).scalars().first()


def _link_evidence(db: Session, incident: models.Incident, logs: Sequence[models.Log]) -> int:
    """Attach evidence logs to an incident, skipping duplicates."""
    existing_ids = {log.id for log in incident.evidence_logs}
    added = 0
    for log in logs:
        if log.id in existing_ids:
            continue
        incident.evidence_logs.append(log)
        existing_ids.add(log.id)
        added += 1
    return added


def _create_incident(
    db: Session, detection: Detection, now: datetime, simulation_id: Optional[int]
) -> models.Incident:
    """Persist a brand new incident from a rule detection."""
    evidence = sorted(detection.evidence, key=lambda item: item.timestamp)
    first_seen = evidence[0].timestamp if evidence else now
    title = TITLE_BY_CATEGORY[detection.category].format(service=detection.service_name)
    description = (
        f"{detection.summary}. Detected by {DETECTION_METHOD_BY_CATEGORY[detection.category]} "
        f"using a {detection.window_seconds}s window. Evidence: {len(evidence)} linked log records."
    )
    incident = models.Incident(
        title=title,
        description=description,
        severity=SEVERITY_BY_CATEGORY.get(detection.category, "MEDIUM"),
        category=detection.category,
        affected_service=detection.service_name,
        status="OPEN",
        first_seen_at=first_seen,
        detected_at=now,
        last_seen_at=now,
        simulation_id=simulation_id,
        detection_method=DETECTION_METHOD_BY_CATEGORY[detection.category],
        related_event_count=len(evidence),
        probable_cause=PROBABLE_CAUSE_BY_CATEGORY[detection.category].format(
            service=detection.service_name
        ),
    )
    db.add(incident)
    db.flush()
    _link_evidence(db, incident, evidence)
    return incident


def process_new_logs(db: Session, new_logs: Sequence[models.Log]) -> list[models.Incident]:
    """Evaluate detection rules for freshly ingested logs.

    Returns the incidents that were *newly created* during this pass so the
    caller can report them and alerts can be dispatched exactly once.
    """
    if not new_logs:
        return []

    now = max((log.timestamp for log in new_logs), default=utcnow())
    detections = _evaluate_rules(db, new_logs, now)

    created: list[models.Incident] = []
    for detection in detections:
        simulation_id = None
        sim_ids = {log.simulation_id for log in detection.evidence if log.simulation_id}
        if len(sim_ids) == 1:
            simulation_id = sim_ids.pop()

        existing = find_open_incident(
            db, detection.service_name, detection.category, simulation_id, now
        )
        if existing is not None:
            _link_evidence(db, existing, detection.evidence)
            existing.related_event_count = len(existing.evidence_logs)
            existing.last_seen_at = now
            db.flush()
            continue

        incident = _create_incident(db, detection, now, simulation_id)
        created.append(incident)

    if created:
        db.commit()
        for incident in created:
            db.refresh(incident)
            alert_manager.notify_incident(db, incident)
        logger.info("Detected %s new incident(s): %s", len(created), [i.id for i in created])
    else:
        db.commit()

    return created


def suggested_actions(category: str) -> list[str]:
    """Return investigation hints for an incident category."""
    return list(SUGGESTED_ACTIONS.get(category, SUGGESTED_ACTIONS[APP_ERROR_CATEGORY]))
