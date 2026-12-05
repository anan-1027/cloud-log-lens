"""Small helper that produces a burst of realistic sample traffic.

Used only by the explicit "Generate sample traffic" button so an empty
deployment can be demonstrated immediately. It never feeds the metric cards
directly - the cards always read from the API.
"""
from __future__ import annotations

import random
import uuid
from datetime import datetime, timezone
from typing import Any

_SERVICES = ["auth-service", "payment-service", "api-gateway"]

_MESSAGES = {
    "auth-service": [
        ("INFO", "Session refreshed for synthetic user"),
        ("INFO", "Token issued for synthetic identity"),
        ("WARN", "Slow token refresh observed"),
        ("ERROR", "Authentication failed for synthetic user: invalid credentials"),
    ],
    "payment-service": [
        ("INFO", "Payment authorization succeeded for synthetic order"),
        ("INFO", "Refund queued for synthetic order"),
        ("WARN", "Slow settlement query observed"),
        ("ERROR", "HTTP 500 Internal Server Error while handling synthetic request"),
    ],
    "api-gateway": [
        ("INFO", "Request routed to upstream service"),
        ("INFO", "Health check passed"),
        ("WARN", "Slow upstream response observed"),
        ("ERROR", "Upstream returned HTTP 502"),
    ],
}


def build_sample_logs(count: int = 30, seed: int | None = None) -> list[dict[str, Any]]:
    """Return ``count`` synthetic log dictionaries shaped like the API payload."""
    from datetime import timedelta

    rng = random.Random(seed)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    logs: list[dict[str, Any]] = []
    for index in range(count):
        service = rng.choice(_SERVICES)
        level, message = rng.choice(_MESSIONS[service])
        timestamp = now - timedelta(seconds=(count - index) * 2)
        logs.append(
            {
                "timestamp": timestamp.isoformat(),
                "service_name": service,
                "log_level": level,
                "message": message,
                "request_id": "req-" + uuid.uuid4().hex[:16],
                "trace_id": "trc-" + uuid.uuid4().hex[:16],
                "response_time_ms": round(rng.uniform(60, 950), 1),
                "environment": "sample",
                "metadata_json": {"source": "dashboard_sample_button"},
            }
        )
    return logs
