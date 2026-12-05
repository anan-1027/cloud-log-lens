"""Tests for the Failure Simulation & Recovery Lab."""
from __future__ import annotations

import time

import pytest

from backend import models
from backend.services import simulation_manager
from simulator.scenarios import SCENARIOS


def test_scenarios_are_listed(client):
    """The API advertises all five supported scenarios."""
    response = client.get("/api/simulations/scenarios")
    assert response.status_code == 200
    scenarios = response.json()
    assert len(scenarios) == 5
    for scenario in scenarios:
        assert scenario["key"]
        assert scenario["expected_detection_condition"]
        assert scenario["target_service"]
        assert scenario["description"]


def test_simulation_start_and_stop(client, db):
    """An experiment can be started, observed and stopped safely."""
    started = client.post(
        "/api/simulations/start",
        json={"scenario_key": "api_latency_spike", "duration_seconds": 30},
    )
    assert started.status_code == 201
    simulation = started.json()
    assert simulation["status"] == "RUNNING"
    assert simulation["scenario_key"] == "api_latency_spike"
    assert simulation["target_service"] == "api-gateway"
    assert simulation["recovery_status"] == "PENDING"
    assert simulation["started_at"]

    # Give the worker a moment to emit the first synthetic events.
    deadline = time.time() + 10
    generated = 0
    while time.time() < deadline:
        detail = client.get(f"/api/simulations/{simulation['id']}").json()
        generated = detail["generated_log_count"]
        if generated > 0:
            break
        time.sleep(0.2)
    assert generated > 0, "the experiment must generate synthetic events"

    stopped = client.post(f"/api/simulations/{simulation['id']}/stop")
    assert stopped.status_code == 200
    assert stopped.json()["status"] == "STOPPING"
    assert stopped.json()["stopped_at"]

    assert simulation_manager.wait_for_idle(timeout=60)

    final = client.get(f"/api/simulations/{simulation['id']}").json()
    assert final["status"] == "STOPPED"
    assert final["recovery_status"] in ("VERIFIED", "FAILED")

    results = client.get(f"/api/simulations/{simulation['id']}/results")
    assert results.status_code == 200
    assert results.json()["simulation_id"] == simulation["id"]


def test_stopping_twice_is_rejected(client):
    """A finished experiment cannot be stopped again."""
    started = client.post(
        "/api/simulations/start",
        json={"scenario_key": "authentication_failure", "duration_seconds": 30},
    )
    sim_id = started.json()["id"]
    client.post(f"/api/simulations/{sim_id}/stop")
    assert simulation_manager.wait_for_idle(timeout=60)

    again = client.post(f"/api/simulations/{sim_id}/stop")
    assert again.status_code == 409


def test_conflicting_simulation_is_rejected(client):
    """Only one experiment may run at a time (default configuration)."""
    first = client.post(
        "/api/simulations/start",
        json={"scenario_key": "service_error_spike", "duration_seconds": 60},
    )
    assert first.status_code == 201

    second = client.post(
        "/api/simulations/start",
        json={"scenario_key": "database_connection_failure", "duration_seconds": 60},
    )
    assert second.status_code == 409
    assert "already running" in second.json()["detail"].lower()

    client.post(f"/api/simulations/{first.json()['id']}/stop")
    assert simulation_manager.wait_for_idle(timeout=60)


def test_all_five_scenarios_can_start_and_finish(client, db):
    """Every scenario starts, generates events, stops and records a result."""
    for key in SCENARIOS:
        started = client.post(
            "/api/simulations/start",
            json={"scenario_key": key, "duration_seconds": 30},
        )
        assert started.status_code == 201, f"{key} failed to start: {started.text}"
        sim_id = started.json()["id"]

        # Let a few events flow so the scenario is genuinely exercised.
        time.sleep(1.5)
        stopped = client.post(f"/api/simulations/{sim_id}/stop")
        assert stopped.status_code == 200, f"{key} failed to stop"
        assert simulation_manager.wait_for_idle(timeout=60)

        detail = client.get(f"/api/simulations/{sim_id}").json()
        assert detail["status"] == "STOPPED", f"{key} did not finish"
        assert detail["generated_log_count"] > 0, f"{key} generated no logs"

        results = client.get(f"/api/simulations/{sim_id}/results")
        assert results.status_code == 200, f"{key} has no result row"


def test_simulation_logs_are_tagged(client, db):
    """Generated log records carry the experiment id."""
    started = client.post(
        "/api/simulations/start",
        json={"scenario_key": "service_error_spike", "duration_seconds": 30},
    )
    sim_id = started.json()["id"]

    deadline = time.time() + 15
    total = 0
    while time.time() < deadline:
        logs = client.get("/api/logs", params={"simulation_id": sim_id, "page_size": 5}).json()
        total = logs["total"]
        if total > 0:
            break
        time.sleep(0.3)

    client.post(f"/api/simulations/{sim_id}/stop")
    assert simulation_manager.wait_for_idle(timeout=60)
    assert total > 0
    assert all(item["simulation_id"] == sim_id for item in logs["items"])


def test_recovery_verification_detects_uncleared_failure(db):
    """Recovery fails while failure logs are still present after the stop."""
    from datetime import timedelta

    from backend.config import settings
    from backend.database import utcnow
    from simulator.scenarios import get_scenario

    scenario = get_scenario("database_connection_failure")
    stopped_at = utcnow() - timedelta(seconds=5)

    simulation = models.Simulation(
        scenario_name=scenario.name,
        scenario_key=scenario.key,
        target_service="payment-service",
        description=scenario.description,
        severity=scenario.severity,
        status="STOPPING",
        started_at=utcnow() - timedelta(seconds=40),
        stopped_at=stopped_at,
        expected_detection_condition=scenario.expected_detection_condition,
        recovery_status="PENDING",
        generated_log_count=10,
    )
    db.add(simulation)
    db.commit()

    # Healthy at the moment of stopping: recovery verifies.
    recovered, count = simulation_manager._verify_recovery(
        db, simulation, scenario, "payment-service", stopped_at
    )
    assert recovered is True
    assert count == 0

    # Inject failure logs *after* the stop: recovery must fail.
    for i in range(settings.recovery_error_limit + 1):
        db.add(
            models.Log(
                timestamp=utcnow(),
                service_name="payment-service",
                log_level="ERROR",
                message="Database connection timeout after 5000ms while loading order",
                environment="test",
                response_time_ms=5000,
            )
        )
    db.commit()

    recovered, count = simulation_manager._verify_recovery(
        db, simulation, scenario, "payment-service", stopped_at
    )
    assert recovered is False
    assert count == settings.recovery_error_limit + 1


def test_experiment_end_to_end_detection_and_recovery(client, db):
    """A real experiment is detected, stopped and recovery-verified."""
    from backend.config import settings

    settings.recovery_observation_seconds = 1.0

    started = client.post(
        "/api/simulations/start",
        json={"scenario_key": "service_communication_failure", "duration_seconds": 40},
    )
    assert started.status_code == 201
    sim_id = started.json()["id"]

    detected_incident = None
    deadline = time.time() + 30
    while time.time() < deadline:
        detail = client.get(f"/api/simulations/{sim_id}").json()
        matches = [i for i in detail["incidents"] if i["category"] == "TRACE_CORRELATED"]
        if matches:
            detected_incident = matches[0]
            break
        time.sleep(0.5)

    assert detected_incident is not None, "the scenario must be detected"
    assert detected_incident["simulation_id"] == sim_id

    stopped = client.post(f"/api/simulations/{sim_id}/stop")
    assert stopped.status_code == 200
    assert simulation_manager.wait_for_idle(timeout=90)

    detail = client.get(f"/api/simulations/{sim_id}").json()
    assert detail["status"] == "STOPPED"
    assert detail["recovery_status"] == "VERIFIED"
    assert detail["verified_recovery_at"]

    result = client.get(f"/api/simulations/{sim_id}/results").json()
    assert result["experiment_status"] == "COMPLETED"
    assert result["recovery_verified"] is True
    assert result["detection_rate"] == 100.0
    assert result["detected_incident_count"] == result["expected_incident_count"] == 1
    assert result["detection_time_seconds"] is not None
    assert result["detection_time_seconds"] >= 0
    assert result["recovery_time_seconds"] is not None
    assert result["recovery_time_seconds"] >= result["detection_time_seconds"]

    # Recovery resolves the linked incident.
    assert detail["incidents"][0]["status"] == "RESOLVED"
