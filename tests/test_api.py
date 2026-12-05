"""Tests for the HTTP surface: health, documentation and error handling."""
from __future__ import annotations


def test_health_endpoint(client):
    """GET /health reports status, database connectivity and version."""
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["database"] == "connected"
    assert body["version"]
    assert body["environment"]


def test_root_endpoint_points_at_docs(client):
    """GET / returns service metadata and documentation links."""
    response = client.get("/")
    assert response.status_code == 200
    body = response.json()
    assert body["docs"] == "/docs"
    assert body["health"] == "/health"


def test_swagger_docs_available(client):
    """The auto-generated OpenAPI documentation is served at /docs."""
    assert client.get("/docs").status_code == 200
    assert client.get("/openapi.json").status_code == 200


def test_metrics_endpoints_respond(client):
    """Every metrics endpoint answers successfully on an empty database."""
    for path in (
        "/api/metrics/overview",
        "/api/metrics/timeline",
        "/api/metrics/services",
        "/api/metrics/experiments",
    ):
        response = client.get(path)
        assert response.status_code == 200, f"{path} -> {response.status_code}"


def test_scenarios_endpoint(client):
    """All five failure scenarios are advertised."""
    response = client.get("/api/simulations/scenarios")
    assert response.status_code == 200
    keys = {scenario["key"] for scenario in response.json()}
    assert keys == {
        "database_connection_failure",
        "api_latency_spike",
        "authentication_failure",
        "service_error_spike",
        "service_communication_failure",
    }


def test_incident_status_validation(client, make_log):
    """PATCH rejects an unknown incident status with 422."""
    batch = [
        make_log(service="payment-service", level="ERROR", message="HTTP 500 Internal Server Error")
        for _ in range(12)
    ]
    client.post("/api/logs/batch", json={"logs": batch})
    incidents = client.get("/api/incidents").json()["items"]
    assert incidents, "expected an incident from the error spike"

    response = client.patch(f"/api/incidents/{incidents[0]['id']}", json={"status": "BROKEN"})
    assert response.status_code == 422


def test_unknown_incident_returns_404(client):
    """Missing incidents produce a 404 on detail, timeline and patch."""
    assert client.get("/api/incidents/424242").status_code == 404
    assert client.get("/api/incidents/424242/timeline").status_code == 404
    assert (
        client.patch("/api/incidents/424242", json={"status": "OPEN"}).status_code == 404
    )


def test_simulation_endpoints_validation(client):
    """Starting an unknown scenario returns a helpful 404, not a 500."""
    response = client.post("/api/simulations/start", json={"scenario_key": "does_not_exist"})
    assert response.status_code == 404
    assert "Unknown scenario" in response.json()["detail"]

    assert client.get("/api/simulations/999999").status_code == 404
    assert client.get("/api/simulations/999999/results").status_code == 404


def test_incident_listing_filters(client, make_log):
    """Severity/status/service filters narrow the incident list."""
    batch = [
        make_log(service="payment-service", level="ERROR", message="HTTP 500 Internal Server Error")
        for _ in range(12)
    ]
    client.post("/api/logs/batch", json={"logs": batch})

    everything = client.get("/api/incidents").json()
    assert everything["total"] >= 1

    critical = client.get("/api/incidents", params={"severity": "CRITICAL"}).json()
    assert critical["total"] >= 1

    none = client.get("/api/incidents", params={"severity": "LOW"}).json()
    assert none["total"] == 0

    by_service = client.get(
        "/api/incidents", params={"service": "payment-service"}
    ).json()
    assert by_service["total"] >= 1

    wrong_service = client.get(
        "/api/incidents", params={"service": "no-such-service"}
    ).json()
    assert wrong_service["total"] == 0
