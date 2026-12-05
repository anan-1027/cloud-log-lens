"""Tests for log ingestion, filtering and persistence."""
from __future__ import annotations

from backend import models


def test_single_log_ingestion(client, make_log):
    """A single valid log is stored and readable by id."""
    response = client.post("/api/logs", json=make_log())
    assert response.status_code == 201
    payload = response.json()
    assert payload["id"] > 0
    assert payload["service_name"] == "api-gateway"
    assert payload["log_level"] == "INFO"

    fetched = client.get(f"/api/logs/{payload['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["message"] == payload["message"]


def test_batch_log_ingestion(client, make_log):
    """Batch ingestion stores every record and reports the count."""
    batch = [
        make_log(service="auth-service", level="INFO", message=f"Event {i}") for i in range(10)
    ]
    response = client.post("/api/logs/batch", json={"logs": batch})
    assert response.status_code == 201
    body = response.json()
    assert body["inserted"] == 10

    listing = client.get("/api/logs", params={"service": "auth-service"})
    assert listing.status_code == 200
    assert listing.json()["total"] == 10


def test_invalid_log_payload_is_rejected(client):
    """Malformed payloads produce a 422 with a helpful message."""
    response = client.post(
        "/api/logs",
        json={"service_name": "", "log_level": "NOPE", "message": "", "timestamp": "not-a-date"},
    )
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert isinstance(detail, list) and detail

    missing = client.post("/api/logs", json={"log_level": "INFO"})
    assert missing.status_code == 422


def test_batch_size_limit(client, make_log):
    """Oversized batches are refused instead of flooding the database."""
    from backend.config import settings

    settings.max_batch_size = 5
    batch = [make_log(message=f"row {i}") for i in range(10)]
    response = client.post("/api/logs/batch", json={"logs": batch})
    assert response.status_code == 413


def test_log_filtering(client, make_log):
    """Service, level, text, request/trace id and time filters all work."""
    client.post(
        "/api/logs/batch",
        json={
            "logs": [
                make_log(
                    service="payment-service",
                    level="ERROR",
                    message="Database connection timeout while charging",
                    request_id="req-filter",
                    trace_id="trc-filter",
                ),
                make_log(service="auth-service", level="INFO", message="Token issued"),
                make_log(service="api-gateway", level="WARN", message="Slow upstream response"),
            ]
        },
    )

    by_service = client.get("/api/logs", params={"service": "payment-service"}).json()
    assert by_service["total"] == 1

    by_level = client.get("/api/logs", params={"log_level": "ERROR"}).json()
    assert by_level["total"] == 1

    by_search = client.get("/api/logs", params={"search": "timeout"}).json()
    assert by_search["total"] == 1

    by_request = client.get("/api/logs", params={"request_id": "req-filter"}).json()
    assert by_request["total"] == 1

    by_trace = client.get("/api/logs", params={"trace_id": "trc-filter"}).json()
    assert by_trace["total"] == 1

    future = client.get("/api/logs", params={"start": "2099-01-01T00:00:00Z"}).json()
    assert future["total"] == 0

    past = client.get(
        "/api/logs", params={"start": "2000-01-01T00:00:00Z", "end": "2000-01-02T00:00:00Z"}
    ).json()
    assert past["total"] == 0

    bad_level = client.get("/api/logs", params={"log_level": "TRACE"})
    assert bad_level.status_code == 422

    bad_time = client.get("/api/logs", params={"start": "yesterday-ish"})
    assert bad_time.status_code == 422


def test_log_pagination(client, make_log):
    """Pagination returns the correct slice and total count."""
    batch = [make_log(message=f"page test {i}") for i in range(30)]
    client.post("/api/logs/batch", json={"logs": batch})

    page1 = client.get("/api/logs", params={"page": 1, "page_size": 10}).json()
    page2 = client.get("/api/logs", params={"page": 2, "page_size": 10}).json()
    assert page1["total"] == 30
    assert len(page1["items"]) == 10
    assert len(page2["items"]) == 10
    assert page1["items"][0]["id"] != page2["items"][0]["id"]

    empty_page = client.get("/api/logs", params={"page": 99, "page_size": 10}).json()
    assert empty_page["items"] == []


def test_unknown_log_returns_404(client):
    """Asking for a record that does not exist is a clean 404."""
    response = client.get("/api/logs/999999")
    assert response.status_code == 404
    assert "not found" in response.json()["detail"].lower()


def test_database_persistence(client, make_log, db):
    """Records survive closing and reopening a database session."""
    from backend import database

    response = client.post("/api/logs", json=make_log(message="persistent record"))
    assert response.status_code == 201
    log_id = response.json()["id"]

    # A brand new session must still see the row.
    fresh = database.SessionLocal()
    try:
        stored = fresh.get(models.Log, log_id)
        assert stored is not None
        assert stored.message == "persistent record"
        assert stored.timestamp.tzinfo is None  # stored as naive UTC
    finally:
        fresh.close()


def test_api_key_required_when_configured(client, make_log):
    """Setting INGEST_API_KEY protects ingestion endpoints."""
    from backend.config import settings

    settings.ingest_api_key = "super-secret-key"

    no_key = client.post("/api/logs", json=make_log())
    assert no_key.status_code == 401

    wrong_key = client.post(
        "/api/logs", json=make_log(), headers={"X-API-Key": "wrong"}
    )
    assert wrong_key.status_code == 401

    good_key = client.post(
        "/api/logs", json=make_log(), headers={"X-API-Key": "super-secret-key"}
    )
    assert good_key.status_code == 201
