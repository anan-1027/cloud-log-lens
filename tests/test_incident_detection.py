"""Tests for the rule-based incident detection engine."""
from __future__ import annotations

import pytest
from sqlalchemy import func, select

from backend import models
from backend.services import alert_manager, incident_detector


def _incidents(db, category: str | None = None) -> list[models.Incident]:
    stmt = select(models.Incident)
    if category:
        stmt = stmt.where(models.Incident.category == category)
    return list(db.execute(stmt).scalars())


def test_error_spike_detection(client, db, make_log):
    """More than 10 errors inside 60s raises an ERROR_SPIKE incident."""
    batch = [
        make_log(
            service="payment-service",
            level="ERROR",
            message="HTTP 500 Internal Server Error while handling request",
            response_time_ms=200,
        )
        for _ in range(12)
    ]
    response = client.post("/api/logs/batch", json={"logs": batch})
    assert response.status_code == 201

    incidents = _incidents(db, "ERROR_SPIKE")
    assert len(incidents) == 1
    incident = incidents[0]
    assert incident.affected_service == "payment-service"
    assert incident.status == "OPEN"
    assert incident.severity == "CRITICAL"
    assert incident.detection_method == "rule:error_spike"
    assert incident.related_event_count >= 10
    assert incident.probable_cause and "Probable cause" in incident.probable_cause


def test_high_latency_detection(client, db, make_log):
    """Three requests above 1000ms raise a HIGH_LATENCY incident."""
    batch = [
        make_log(
            service="api-gateway",
            level="WARN",
            message=f"Slow request handled in {1500 + i}ms - latency threshold exceeded",
            response_time_ms=1500 + i,
        )
        for i in range(3)
    ]
    client.post("/api/logs/batch", json={"logs": batch})

    incidents = _incidents(db, "HIGH_LATENCY")
    assert len(incidents) == 1
    assert incidents[0].affected_service == "api-gateway"
    assert incidents[0].detection_method == "rule:high_latency"


def test_authentication_failure_detection(client, db, make_log):
    """More than 5 authentication failures inside 30s raises AUTH_FAILURE."""
    batch = [
        make_log(
            service="auth-service",
            level="ERROR",
            message="Authentication failed for synthetic user: invalid credentials",
            response_time_ms=180,
        )
        for _ in range(6)
    ]
    client.post("/api/logs/batch", json={"logs": batch})

    incidents = _incidents(db, "AUTH_FAILURE")
    assert len(incidents) == 1
    assert incidents[0].affected_service == "auth-service"
    assert incidents[0].detection_method == "rule:auth_anomaly"


def test_database_failure_detection(client, db, make_log):
    """Repeated database timeout messages raise a DB_FAILURE incident."""
    batch = [
        make_log(
            service="payment-service",
            level="ERROR",
            message="Database connection timeout after 5000ms while loading order",
            response_time_ms=900,
        )
        for _ in range(3)
    ]
    client.post("/api/logs/batch", json={"logs": batch})

    incidents = _incidents(db, "DB_FAILURE")
    assert len(incidents) == 1
    assert incidents[0].detection_method == "rule:database_failure"


def test_trace_correlation_detection(client, db, make_log):
    """Two errors sharing one trace ID raise a correlated incident."""
    client.post(
        "/api/logs/batch",
        json={
            "logs": [
                make_log(
                    service="api-gateway",
                    level="ERROR",
                    message="Request to payment-service failed: connection refused",
                    trace_id="trc-correlated",
                    request_id="req-correlated",
                ),
                make_log(
                    service="payment-service",
                    level="ERROR",
                    message="Call from api-gateway refused while contacting payment-service",
                    trace_id="trc-correlated",
                    request_id="req-correlated",
                ),
            ]
        },
    )

    incidents = _incidents(db, "TRACE_CORRELATED")
    assert len(incidents) == 1
    assert incidents[0].detection_method == "rule:trace_correlation"


def test_incident_grouping(client, db, make_log):
    """Repeated batches group into ONE incident instead of many."""
    for _ in range(3):
        batch = [
            make_log(
                service="payment-service",
                level="ERROR",
                message="HTTP 500 Internal Server Error while handling request",
                response_time_ms=200,
            )
            for _ in range(12)
        ]
        client.post("/api/logs/batch", json={"logs": batch})

    incidents = _incidents(db, "ERROR_SPIKE")
    assert len(incidents) == 1, "grouping must prevent duplicate incidents"
    assert incidents[0].related_event_count >= 24

    # Evidence logs are attached exactly once.
    evidence_ids = [log.id for log in incidents[0].evidence_logs]
    assert len(evidence_ids) == len(set(evidence_ids))


def test_duplicate_alert_prevention(client, db, make_log):
    """Only one notification is recorded per incident, even when re-notified."""
    batch = [
        make_log(
            service="payment-service",
            level="ERROR",
            message="HTTP 500 Internal Server Error while handling request",
            response_time_ms=200,
        )
        for _ in range(12)
    ]
    client.post("/api/logs/batch", json={"logs": batch})

    incident = _incidents(db, "ERROR_SPIKE")[0]
    assert len(incident.alerts) == 1

    # A second notification attempt for the same incident is suppressed.
    assert alert_manager.notify_incident(db, incident) is None
    db.expire_all()
    refreshed = db.get(models.Incident, incident.id)
    assert len(refreshed.alerts) == 1


def test_discord_disabled_mode(client, db, make_log):
    """With no webhook configured the alert is recorded as DISABLED."""
    from backend.config import settings

    assert settings.discord_webhook_url == ""

    batch = [
        make_log(
            service="auth-service",
            level="ERROR",
            message="Authentication failed for synthetic user: invalid credentials",
        )
        for _ in range(6)
    ]
    client.post("/api/logs/batch", json={"logs": batch})

    incident = _incidents(db, "AUTH_FAILURE")[0]
    assert len(incident.alerts) == 1
    alert = incident.alerts[0]
    assert alert.notification_status == "DISABLED"
    assert alert.notification_channel == "discord"
    assert alert.sent_at is None


def test_discord_failure_is_recorded_not_raised(client, db, make_log, monkeypatch):
    """A webhook network failure is captured in the alerts table."""
    from backend.config import settings

    settings.discord_webhook_url = "https://discord.example/api/webhooks/1/token"

    def _boom(*_args, **_kwargs):
        raise ConnectionError("network down")

    monkeypatch.setattr(alert_manager.requests, "post", _boom)

    batch = [
        make_log(
            service="auth-service",
            level="ERROR",
            message="Authentication failed for synthetic user: invalid credentials",
        )
        for _ in range(6)
    ]
    response = client.post("/api/logs/batch", json={"logs": batch})
    assert response.status_code == 201, "ingestion must survive Discord outages"

    incident = _incidents(db, "AUTH_FAILURE")[0]
    alert = incident.alerts[0]
    assert alert.notification_status == "FAILED"
    assert alert.error_message
    assert "token" not in (alert.error_message or "")


def test_normal_traffic_does_not_create_incidents(client, db):
    """Healthy traffic never trips any rule."""
    from simulator import simulation_engine as engine

    logs = [engine.generate_normal_event() for _ in range(150)]
    for log in logs:
        log["timestamp"] = log["timestamp"].isoformat()
    response = client.post("/api/logs/batch", json={"logs": logs})
    assert response.status_code == 201
    assert response.json()["incidents_detected"] == []

    assert _incidents(db) == []


def test_evidence_logs_are_attached(client, db, make_log):
    """The incident stores the log records that triggered detection."""
    batch = [
        make_log(
            service="payment-service",
            level="ERROR",
            message="HTTP 500 Internal Server Error while handling request",
            response_time_ms=200,
            request_id=f"req-{i}",
            trace_id=f"trc-{i}",
        )
        for i in range(12)
    ]
    client.post("/api/logs/batch", json={"logs": batch})

    detail = client.get(f"/api/incidents/{_incidents(db)[0].id}").json()
    assert len(detail["supporting_logs"]) >= 10
    assert detail["suggested_actions"]
    assert detail["related_trace_ids"]
    assert detail["probable_cause"].startswith("Probable cause")
