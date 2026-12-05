"""Aggregation helpers that power the metrics endpoints.

Every number returned here is computed from rows actually stored in the
database - nothing is hardcoded or faked.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend import models
from backend.database import utcnow
from backend.schemas import (
    ExperimentAggregate,
    ExperimentSummary,
    OverviewOut,
    ServiceHealth,
    TimelinePoint,
)

logger = logging.getLogger(__name__)

MAX_TIMELINE_ROWS = 200_000


def _service_totals(db: Session, since: Optional[datetime] = None) -> dict[str, dict]:
    """Return per-service log counters keyed by service name."""
    stmt = select(
        models.Log.service_name,
        models.Log.log_level,
        func.count(models.Log.id),
        func.avg(models.Log.response_time_ms),
        func.max(models.Log.response_time_ms),
    ).group_by(models.Log.service_name, models.Log.log_level)
    if since is not None:
        stmt = stmt.where(models.Log.timestamp >= since)

    totals: dict[str, dict] = {}
    for service, level, count, avg_rt, max_rt in db.execute(stmt):
        entry = totals.setdefault(
            service,
            {
                "total": 0,
                "INFO": 0,
                "WARN": 0,
                "ERROR": 0,
                "avg_rt": [],
                "max_rt": 0.0,
            },
        )
        entry["total"] += count
        entry[level] = entry.get(level, 0) + count
        if avg_rt is not None:
            entry["avg_rt"].append(float(avg_rt))
        if max_rt is not None:
            entry["max_rt"] = max(entry["max_rt"], float(max_rt))
    return totals


def _open_incident_counts(db: Session) -> dict[str, int]:
    """Count OPEN/ACKNOWLEDGED incidents per service."""
    stmt = (
        select(models.Incident.affected_service, func.count(models.Incident.id))
        .where(models.Incident.status.in_(["OPEN", "ACKNOWLEDGED"]))
        .group_by(models.Incident.affected_service)
    )
    return {service: count for service, count in db.execute(stmt)}


def _health_status(error_count: int, total: int, open_incidents: int) -> str:
    """Derive a simple health label from counters."""
    if open_incidents > 0:
        return "DEGRADED"
    if total == 0:
        return "IDLE"
    error_rate = error_count / total
    if error_rate >= 0.10:
        return "UNHEALTHY"
    if error_rate >= 0.03:
        return "DEGRADED"
    return "HEALTHY"


def overview(db: Session) -> OverviewOut:
    """Build the executive overview payload."""
    level_counts = dict(
        db.execute(
            select(models.Log.log_level, func.count(models.Log.id)).group_by(models.Log.log_level)
        ).all()
    )
    total_logs = sum(level_counts.values())

    status_counts = dict(
        db.execute(
            select(models.Incident.status, func.count(models.Incident.id)).group_by(
                models.Incident.status
            )
        ).all()
    )
    active_simulations = db.execute(
        select(func.count(models.Simulation.id)).where(models.Simulation.status == "RUNNING")
    ).scalar_one()

    totals = _service_totals(db)
    open_by_service = _open_incident_counts(db)

    services = []
    for name in sorted(totals):
        entry = totals[name]
        open_count = open_by_service.get(name, 0)
        avg_values = entry["avg_rt"]
        services.append(
            ServiceHealth(
                service_name=name,
                total_logs=entry["total"],
                info_count=entry.get("INFO", 0),
                warn_count=entry.get("WARN", 0),
                error_count=entry.get("ERROR", 0),
                error_rate=round(entry.get("ERROR", 0) / entry["total"], 4) if entry["total"] else 0.0,
                avg_response_time_ms=round(sum(avg_values) / len(avg_values), 1) if avg_values else None,
                max_response_time_ms=entry["max_rt"] or None,
                open_incidents=open_count,
                status=_health_status(entry.get("ERROR", 0), entry["total"], open_count),
            )
        )

    return OverviewOut(
        total_logs=total_logs,
        info_count=level_counts.get("INFO", 0),
        warn_count=level_counts.get("WARN", 0),
        error_count=level_counts.get("ERROR", 0),
        open_incidents=status_counts.get("OPEN", 0),
        acknowledged_incidents=status_counts.get("ACKNOWLEDGED", 0),
        resolved_incidents=status_counts.get("RESOLVED", 0),
        active_simulations=active_simulations,
        total_incidents=sum(status_counts.values()),
        services=services,
        generated_at=utcnow(),
    )


def _granularity_for(window_seconds: float) -> tuple[str, timedelta]:
    """Pick a sensible bucket size for the requested time range."""
    if window_seconds <= 2 * 3600:
        return "1m", timedelta(minutes=1)
    if window_seconds <= 24 * 3600:
        return "5m", timedelta(minutes=5)
    if window_seconds <= 7 * 24 * 3600:
        return "1h", timedelta(hours=1)
    return "6h", timedelta(hours=6)


def timeline(
    db: Session,
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
) -> tuple[list[TimelinePoint], str]:
    """Return bucketed log/error counts over a time range."""
    end = end or utcnow()
    start = start or (end - timedelta(hours=1))
    granularity, delta = _granularity_for((end - start).total_seconds())

    stmt = (
        select(models.Log.timestamp, models.Log.log_level)
        .where(models.Log.timestamp >= start, models.Log.timestamp <= end)
        .order_by(models.Log.timestamp)
        .limit(MAX_TIMELINE_ROWS)
    )
    rows = db.execute(stmt).all()

    buckets: dict[datetime, dict[str, int]] = {}
    for timestamp, level in rows:
        elapsed = (timestamp - start).total_seconds()
        index = int(elapsed // delta.total_seconds())
        bucket = start + delta * index
        entry = buckets.setdefault(bucket, {"total": 0, "INFO": 0, "WARN": 0, "ERROR": 0})
        entry["total"] += 1
        entry[level] = entry.get(level, 0) + 1

    points = [
        TimelinePoint(
            bucket=bucket,
            total_logs=values["total"],
            error_logs=values["ERROR"],
            warn_logs=values["WARN"],
            info_logs=values["INFO"],
        )
        for bucket, values in sorted(buckets.items())
    ]
    return points, granularity


def services(db: Session) -> list[ServiceHealth]:
    """Return service-wise statistics (same shape as the overview cards)."""
    overview_payload = overview(db)
    return overview_payload.services


def experiments(db: Session) -> ExperimentSummary:
    """Aggregate every finished experiment, grouped by scenario."""
    rows = db.execute(
        select(models.ExperimentResult, models.Simulation.scenario_name)
        .join(models.Simulation, models.ExperimentResult.simulation_id == models.Simulation.id)
        .order_by(models.ExperimentResult.created_at.desc())
    ).all()

    grouped: dict[str, list[models.ExperimentResult]] = {}
    for result, scenario_name in rows:
        grouped.setdefault(scenario_name, []).append(result)

    def _avg(values: list[Optional[float]]) -> Optional[float]:
        present = [v for v in values if v is not None]
        return round(sum(present) / len(present), 2) if present else None

    by_scenario: list[ExperimentAggregate] = []
    for scenario_name, results in sorted(grouped.items()):
        by_scenario.append(
            ExperimentAggregate(
                scenario_name=scenario_name,
                experiment_count=len(results),
                avg_detection_time_seconds=_avg([r.detection_time_seconds for r in results]),
                avg_recovery_time_seconds=_avg([r.recovery_time_seconds for r in results]),
                avg_detection_rate=_avg([r.detection_rate for r in results]),
                total_false_positives=sum(r.false_positive_count for r in results),
                recovery_verified_count=sum(1 for r in results if r.recovery_verified),
            )
        )

    all_results = [r for results in grouped.values() for r in results]
    return ExperimentSummary(
        total_experiments=len(all_results),
        avg_mttd_seconds=_avg([r.detection_time_seconds for r in all_results]),
        avg_mttr_seconds=_avg([r.recovery_time_seconds for r in all_results]),
        avg_detection_rate=_avg([r.detection_rate for r in all_results]),
        total_false_positives=sum(r.false_positive_count for r in all_results),
        recovery_verified_count=sum(1 for r in all_results if r.recovery_verified),
        by_scenario=by_scenario,
    )
