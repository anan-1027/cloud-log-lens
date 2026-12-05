"""Tests for metrics aggregation and the experiment performance calculations."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select

from backend import models
from backend.database import utcnow
from backend.services import metrics_calculator, simulation_manager
from simulator.scenarios import get_scenario


def test_overview_counters(client, make_log):
    """Overview reflects the actual log level and incident counters."""
    empty = client.get("/api/metrics/overview").json()
    assert empty["total_logs"] == 0
    assert empty["open_incidents"] == 0
    assert empty["services"] == []

    client.post(
        "/api/logs/batch",
        json={
            "logs": [
                make_log(service="auth-service", level="INFO", message="Token issued"),
                make_log(service="auth-service", level="WARN", message="Slow token refresh"),
                make_log(service="payment-service", level="INFO", message="Payment succeeded"),
            ]
        },
    )

    overview = client.get("/api/metrics/overview").json()
    assert overview["total_logs"] == 3
    assert overview["info_count"] == 2
    assert overview["warn_count"] == 1
    assert overview["error_count"] == 0
    assert {s["service_name"] for s in overview["services"]} == {"auth-service", "payment-service"}

    health = {s["service_name"]: s["status"] for s in overview["services"]}
    assert health["auth-service"] == "IDLE" or health["auth-service"] in (
        "HEALTHY",
        "IDLE",
    )


def test_timeline_buckets(client, make_log):
    """The timeline endpoint returns ordered buckets with counts."""
    client.post(
        "/api/logs/batch",
        json={"logs": [make_log(message=f"event {i}") for i in range(5)]},
    )

    body = client.get("/api/metrics/timeline").json()
    assert body["granularity"] in ("1m", "5m", "1h", "6h")
    assert len(body["points"]) >= 1
    assert sum(p["total_logs"] for p in body["points"]) == 5

    buckets = [p["bucket"] for p in body["points"]]
    assert buckets == sorted(buckets)


def test_services_statistics(client, make_log):
    """Per-service statistics include counts, latency and health labels."""
    client.post(
        "/api/logs/batch",
        json={
            "logs": [
                make_log(service="api-gateway", level="INFO", response_time_ms=100),
                make_log(service="api-gateway", level="WARN", response_time_ms=800),
                make_log(service="api-gateway", level="ERROR", response_time_ms=900),
            ]
        },
    )

    services = client.get("/api/metrics/services").json()
    target = next(s for s in services if s["service_name"] == "api-gateway")
    assert target["total_logs"] == 3
    assert target["error_count"] == 1
    assert target["warn_count"] == 1
    assert target["max_response_time_ms"] == 900
    assert target["status"] in ("HEALTHY", "DEGRADED", "UNHEALTHY")


def _seed_experiment(db, *, start_seconds_ago=60, detect_seconds_ago=54, with_incident=True):
    """Insert an experiment plus (optionally) its detected incident."""
    scenario = get_scenario("service_communication_failure")
    now = utcnow()
    simulation = models.Simulation(
        scenario_name=scenario.name,
        scenario_key=scenario.key,
        target_service="api-gateway",
        description=scenario.description,
        severity=scenario.severity,
        status="STOPPING",
        started_at=now - timedelta(seconds=start_seconds_ago),
        stopped_at=now - timedelta(seconds=20),
        expected_detection_condition=scenario.expected_detection_condition,
        recovery_status="PENDING",
        generated_log_count=120,
    )
    db.add(simulation)
    db.flush()

    incident = None
    if with_incident:
        incident = models.Incident(
            title="Correlated trace failures involving api-gateway",
            description="Two errors share one trace ID.",
            severity="HIGH",
            category=scenario.category,
            affected_service="api-gateway",
            status="OPEN",
            first_seen_at=now - timedelta(seconds=detect_seconds_ago + 1),
            detected_at=now - timedelta(seconds=detect_seconds_ago),
            simulation_id=simulation.id,
            detection_method="rule:trace_correlation",
            related_event_count=2,
            probable_cause="Probable cause: correlated failures.",
        )
        db.add(incident)
    db.commit()
    return simulation, incident


def test_mttd_calculation(client, db):
    """MTTD = incident.detected_at - simulation.started_at."""
    simulation, incident = _seed_experiment(db, start_seconds_ago=60, detect_seconds_ago=54)
    simulation_manager._finalise(db, simulation)
    db.expire_all()

    result = client.get(f"/api/simulations/{simulation.id}/results").json()
    assert result["detection_time_seconds"] is not None
    # 60s since start, detected 54s ago -> ~6 seconds.
    assert 5.0 <= result["detection_time_seconds"] <= 7.5
    assert result["incident_id"] == incident.id


def test_mttr_calculation(client, db):
    """MTTR = verified_recovery_at - simulation.started_at (experiment-specific)."""
    simulation, _ = _seed_experiment(db, start_seconds_ago=60, detect_seconds_ago=54)
    simulation_manager._finalise(db, simulation)
    db.expire_all()

    result = client.get(f"/api/simulations/{simulation.id}/results").json()
    assert result["recovery_verified"] is True
    assert result["recovery_time_seconds"] is not None
    # Recovery is verified "now", 60s after the experiment started.
    assert 58.0 <= result["recovery_time_seconds"] <= 70.0
    assert result["recovery_time_seconds"] >= result["detection_time_seconds"]

    detail = client.get(f"/api/simulations/{simulation.id}").json()
    assert detail["recovery_status"] == "VERIFIED"
    assert detail["verified_recovery_at"]


def test_detection_rate(client, db):
    """Detection rate = detected / expected * 100, computed from real rows."""
    simulation, _ = _seed_experiment(db)
    simulation_manager._finalise(db, simulation)
    db.expire_all()

    result = client.get(f"/api/simulations/{simulation.id}/results").json()
    assert result["expected_incident_count"] == 1
    assert result["detected_incident_count"] == 1
    assert result["detection_rate"] == 100.0
    assert result["experiment_status"] == "COMPLETED"


def test_detection_missed_reports_zero_rate(client, db):
    """A scenario that never trips a rule reports 0% and DETECTION_MISSED."""
    simulation, _ = _seed_experiment(db, with_incident=False)
    simulation_manager._finalise(db, simulation)
    db.expire_all()

    result = client.get(f"/api/simulations/{simulation.id}/results").json()
    assert result["detected_incident_count"] == 0
    assert result["detection_rate"] == 0.0
    assert result["experiment_status"] == "DETECTION_MISSED"
    assert result["incident_id"] is None


def test_false_positive_count(client, db):
    """Baseline incidents raised during the window count as false positives."""
    simulation, _ = _seed_experiment(db, start_seconds_ago=60, detect_seconds_ago=54)

    # An unrelated incident produced by normal traffic inside the window.
    now = utcnow()
    db.add(
        models.Incident(
            title="Error spike detected on auth-service",
            description="Baseline traffic spike.",
            severity="CRITICAL",
            category="ERROR_SPIKE",
            affected_service="auth-service",
            status="OPEN",
            first_seen_at=now - timedelta(seconds=40),
            detected_at=now - timedelta(seconds=40),
            detection_method="rule:error_spike",
            related_event_count=12,
        )
    )
    db.commit()

    simulation_manager._finalise(db, simulation)
    db.expire_all()

    result = client.get(f"/api/simulations/{simulation.id}/results").json()
    assert result["false_positive_count"] == 1


def test_experiment_aggregation(client, db):
    """The experiments endpoint aggregates finished runs by scenario."""
    first, _ = _seed_experiment(db, start_seconds_ago=60, detect_seconds_ago=54)
    simulation_manager._finalise(db, first)

    second, _ = _seed_experiment(db, start_seconds_ago=80, detect_seconds_ago=70)
    simulation_manager._finalise(db, second)
    db.expire_all()

    body = client.get("/api/metrics/experiments").json()
    assert body["total_experiments"] == 2
    assert body["avg_mttd_seconds"] is not None
    assert body["avg_mttr_seconds"] is not None
    assert body["avg_detection_rate"] == 100.0
    assert body["recovery_verified_count"] == 2

    scenario_row = body["by_scenario"][0]
    assert scenario_row["scenario_name"] == "Service Communication Failure"
    assert scenario_row["experiment_count"] == 2
    assert 5.0 <= scenario_row["avg_detection_time_seconds"] <= 25.0


def test_experiment_summary_handles_zero_denominator(db):
    """A result row with zero expected incidents never divides by zero."""
    simulation, _ = _seed_experiment(db, with_incident=False)
    db.add(
        models.ExperimentResult(
            simulation_id=simulation.id,
            expected_incident_count=0,
            detected_incident_count=0,
            false_positive_count=0,
            detection_rate=0.0,
            recovery_verified=False,
            experiment_status="NO_EXPECTATION",
            created_at=utcnow(),
        )
    )
    db.commit()

    summary = metrics_calculator.experiments(db)
    assert summary.total_experiments == 1
    assert summary.avg_detection_rate == 0.0


def test_metrics_on_empty_database(client):
    """Metrics endpoints stay well behaved before any data arrives."""
    overview = client.get("/api/metrics/overview").json()
    assert overview["total_logs"] == 0
    assert overview["services"] == []

    timeline = client.get("/api/metrics/timeline").json()
    assert timeline["points"] == []

    experiments = client.get("/api/metrics/experiments").json()
    assert experiments["total_experiments"] == 0
    assert experiments["by_scenario"] == []
    assert experiments["avg_mttd_seconds"] is None
