"""Synthetic log generation for CloudLog Lens.

The engine produces *deterministic schedules* of synthetic log events for a
given scenario. Events are pre-computed from a duration so that a simulation
never spawns an uncontrolled background loop: the caller simply walks the
schedule at its own pace.

All generated data is synthetic. No real credentials, personal information or
financial data is ever produced, and nothing in this module harms the host
system.
"""
from __future__ import annotations

import random
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from simulator.scenarios import (
    CATEGORY_AUTH_FAILURE,
    CATEGORY_DB_FAILURE,
    CATEGORY_ERROR_SPIKE,
    CATEGORY_HIGH_LATENCY,
    CATEGORY_TRACE_CORRELATED,
    SERVICES,
    Scenario,
)

LogDict = dict[str, Any]

#: Seconds of healthy traffic injected before the failure begins.
DEFAULT_ONSET_SECONDS = 5.0

# ---------------------------------------------------------------------------
# Normal (healthy) traffic catalogues
# ---------------------------------------------------------------------------
_NORMAL_MESSAGES: dict[str, list[tuple[str, str]]] = {
    "auth-service": [
        ("INFO", "Session refreshed for synthetic user"),
        ("INFO", "Login challenge issued for synthetic identity"),
        ("INFO", "Token issued for synthetic identity"),
        ("INFO", "Session validated for synthetic user"),
        ("INFO", "MFA envelope accepted for synthetic identity"),
        ("WARN", "Slow token refresh observed"),
        ("WARN", "Rate limiter engaged for synthetic client"),
        ("ERROR", "Unhandled exception while parsing synthetic claims"),
    ],
    "payment-service": [
        ("INFO", "Payment authorization succeeded for synthetic order"),
        ("INFO", "Refund queued for synthetic order"),
        ("INFO", "Webhook delivered to synthetic endpoint"),
        ("INFO", "Settlement batch flushed for synthetic order"),
        ("WARN", "Slow settlement query observed"),
        ("WARN", "Retrying payment authorization (attempt 2)"),
        ("ERROR", "Unhandled exception while settling synthetic order"),
    ],
    "api-gateway": [
        ("INFO", "Request routed to upstream service"),
        ("INFO", "Health check passed"),
        ("INFO", "Cache hit for synthetic route"),
        ("INFO", "Rate limit window refreshed"),
        ("WARN", "Slow upstream response observed"),
        ("WARN", "Retrying upstream request"),
        ("ERROR", "Upstream returned HTTP 502"),
        ("ERROR", "Rate limit exceeded for synthetic client"),
    ],
}

#: Relative weights of normal log levels.
_NORMAL_LEVEL_WEIGHTS = {"INFO": 0.84, "WARN": 0.13, "ERROR": 0.03}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _now() -> datetime:
    """Current UTC time as a naive datetime (the storage convention)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def new_request_id() -> str:
    """Generate a synthetic request identifier."""
    return "req-" + uuid.uuid4().hex[:16]


def new_trace_id() -> str:
    """Generate a synthetic trace identifier."""
    return "trc-" + uuid.uuid4().hex[:16]


def make_log(
    service: str,
    level: str,
    message: str,
    *,
    response_time_ms: Optional[float] = None,
    request_id: Optional[str] = None,
    trace_id: Optional[str] = None,
    environment: str = "development",
    simulation_id: Optional[int] = None,
    metadata: Optional[dict[str, Any]] = None,
    timestamp: Optional[datetime] = None,
) -> LogDict:
    """Assemble a log dictionary shaped like the API payload."""
    return {
        "timestamp": timestamp or _now(),
        "service_name": service,
        "log_level": level,
        "message": message,
        "request_id": request_id or new_request_id(),
        "trace_id": trace_id or new_trace_id(),
        "response_time_ms": response_time_ms,
        "environment": environment,
        "simulation_id": simulation_id,
        "metadata_json": metadata,
    }


# ---------------------------------------------------------------------------
# Normal traffic
# ---------------------------------------------------------------------------
def generate_normal_event(
    service: Optional[str] = None,
    rng: Optional[random.Random] = None,
    environment: str = "development",
    simulation_id: Optional[int] = None,
) -> LogDict:
    """Generate one realistic healthy log event."""
    rng = rng or random.Random()
    target = service or rng.choice(list(SERVICES))
    messages = _NORMAL_MESSAGES.get(target, _NORMAL_MESSAGES["api-gateway"])

    level = rng.choices(
        list(_NORMAL_LEVEL_WEIGHTS), weights=list(_NORMAL_LEVEL_WEIGHTS.values()), k=1
    )[0]
    candidates = [m for m in messages if m[0] == level] or [m for m in messages if m[0] == "INFO"]
    message = rng.choice(candidates)[1]

    if level == "INFO":
        response_time = round(rng.uniform(40, 450), 1)
    elif level == "WARN":
        response_time = round(rng.uniform(600, 950), 1)
    else:
        response_time = round(rng.uniform(300, 900), 1)

    return make_log(
        target,
        level,
        message,
        response_time_ms=response_time,
        environment=environment,
        simulation_id=simulation_id,
        metadata={"synthetic": True, "traffic": "normal"},
    )


def generate_normal_batch(
    count: int,
    rng: Optional[random.Random] = None,
    environment: str = "development",
    services: Optional[list[str]] = None,
    simulation_id: Optional[int] = None,
) -> list[LogDict]:
    """Generate ``count`` healthy log events spread across the services."""
    rng = rng or random.Random()
    pool = services or list(SERVICES)
    return [
        generate_normal_event(rng.choice(pool), rng, environment, simulation_id)
        for _ in range(max(0, count))
    ]


def build_normal_schedule(
    duration_seconds: float,
    rate_per_second: float,
    rng: random.Random,
    environment: str = "development",
    services: Optional[list[str]] = None,
    simulation_id: Optional[int] = None,
) -> list[tuple[float, LogDict]]:
    """Return ``(offset_seconds, log)`` pairs for healthy traffic."""
    if duration_seconds <= 0 or rate_per_second <= 0:
        return []
    step = 1.0 / rate_per_second
    events: list[tuple[float, LogDict]] = []
    offset = 0.0
    while offset < duration_seconds:
        events.append((offset, generate_normal_event(None, rng, environment, simulation_id)))
        offset += step
    return events


# ---------------------------------------------------------------------------
# Failure schedules
# ---------------------------------------------------------------------------
def _db_failure_events(
    scenario: Scenario, duration: float, target: str, env: str, sim_id: int, rng: random.Random
) -> list[tuple[float, LogDict]]:
    """Connection timeouts every 4s with an ERROR every other event.

    Sustains ~7.5 errors/minute: enough to trip the database rule (>=3 in 60s)
    while staying below the generic error-spike rule (>10 in 60s).
    """
    messages = [
        "Database connection timeout after 5000ms while loading synthetic order",
        "Failed to acquire connection from payment persistence pool: timeout",
        "Payment persistence unavailable - database connection refused",
        "Database query aborted: synthetic transaction could not be started",
    ]
    warn_messages = [
        "Retrying database query (attempt 3)",
        "Connection pool near exhaustion for payment persistence",
    ]
    events: list[tuple[float, LogDict]] = []
    offset = DEFAULT_ONSET_SECONDS
    index = 0
    while offset < duration:
        if index % 2 == 0:
            log = make_log(
                target,
                "ERROR",
                rng.choice(messages),
                response_time_ms=round(rng.uniform(4800, 5600), 1),
                environment=env,
                simulation_id=sim_id,
                metadata={"synthetic": True, "scenario": scenario.key},
            )
        else:
            log = make_log(
                target,
                "WARN",
                rng.choice(warn_messages),
                response_time_ms=round(rng.uniform(900, 990), 1),
                environment=env,
                simulation_id=sim_id,
                metadata={"synthetic": True, "scenario": scenario.key},
            )
        events.append((offset, log))
        offset += 4.0
        index += 1
    return events


def _latency_events(
    scenario: Scenario, duration: float, target: str, env: str, sim_id: int, rng: random.Random
) -> list[tuple[float, LogDict]]:
    """Slow requests every 3s with response times above the threshold."""
    messages = [
        "Slow request handled in {rt}ms - latency threshold exceeded",
        "Upstream response delayed {rt}ms for synthetic route",
        "Request completed in {rt}ms - degraded latency budget",
    ]
    events: list[tuple[float, LogDict]] = []
    offset = DEFAULT_ONSET_SECONDS
    while offset < duration:
        rt = round(rng.uniform(1400, 4500), 1)
        level = rng.choice(["WARN", "WARN", "ERROR"])
        log = make_log(
            target,
            level,
            rng.choice(messages).format(rt=int(rt)),
            response_time_ms=rt,
            environment=env,
            simulation_id=sim_id,
            metadata={"synthetic": True, "scenario": scenario.key},
        )
        events.append((offset, log))
        offset += 3.0
    return events


def _auth_events(
    scenario: Scenario, duration: float, target: str, env: str, sim_id: int, rng: random.Random
) -> list[tuple[float, LogDict]]:
    """Bursts of 7 authentication failures every 65 seconds.

    The burst keeps the 30-second rule (>5 failures) happy while the long gap
    keeps the total below the generic error-spike rule (>10 in 60s).
    """
    messages = [
        "Authentication failed for synthetic user: invalid credentials",
        "Rejected login attempt - invalid credential format for synthetic identity",
        "Authentication failure for synthetic identity usr_{n}",
        "Credential check rejected for synthetic identity (expired token)",
    ]
    events: list[tuple[float, LogDict]] = []
    offset = DEFAULT_ONSET_SECONDS
    while offset < duration:
        for i in range(7):
            t = offset + i * 1.1
            if t >= duration:
                break
            log = make_log(
                target,
                "ERROR",
                rng.choice(messages).format(n=rng.randint(1000, 9999)),
                response_time_ms=round(rng.uniform(120, 420), 1),
                environment=env,
                simulation_id=sim_id,
                metadata={"synthetic": True, "scenario": scenario.key},
            )
            events.append((t, log))
        offset += 65.0
    return events


def _error_spike_events(
    scenario: Scenario, duration: float, target: str, env: str, sim_id: int, rng: random.Random
) -> list[tuple[float, LogDict]]:
    """HTTP 500s every 2.5s: ~24 errors/minute, well above the spike rule."""
    messages = [
        "HTTP 500 Internal Server Error while handling synthetic request",
        "Unhandled application exception: ValueError('synthetic failure')",
        "Request failed with status 500 for synthetic route",
        "Application exception during synthetic order processing",
    ]
    events: list[tuple[float, LogDict]] = []
    offset = DEFAULT_ONSET_SECONDS
    while offset < duration:
        log = make_log(
            target,
            "ERROR",
            rng.choice(messages),
            response_time_ms=round(rng.uniform(250, 850), 1),
            environment=env,
            simulation_id=sim_id,
            metadata={"synthetic": True, "scenario": scenario.key},
        )
        events.append((offset, log))
        # A slow warning alongside the errors keeps the stream realistic.
        events.append(
            (
                offset + 1.0,
                make_log(
                    target,
                    "WARN",
                    "Retrying failed upstream call",
                    response_time_ms=round(rng.uniform(600, 950), 1),
                    environment=env,
                    simulation_id=sim_id,
                    metadata={"synthetic": True, "scenario": scenario.key},
                ),
            )
        )
        offset += 2.5
    return events


def _communication_events(
    scenario: Scenario, duration: float, target: str, env: str, sim_id: int, rng: random.Random
) -> list[tuple[float, LogDict]]:
    """Correlated failure pairs sharing one trace ID every 12 seconds."""
    downstream = ["payment-service", "auth-service"]
    pairs = [
        (
            ("Request to {svc} failed: connection refused", "api-gateway"),
            ("Call from api-gateway refused while contacting {svc}", "{svc}"),
        ),
        (
            ("Request to {svc} failed: request timeout after 800ms", "api-gateway"),
            ("Inbound request from api-gateway timed out", "{svc}"),
        ),
    ]
    events: list[tuple[float, LogDict]] = []
    offset = DEFAULT_ONSET_SECONDS
    while offset < duration:
        svc = rng.choice(downstream)
        trace_id = new_trace_id()
        request_id = new_request_id()
        (first_tpl, first_svc), (second_tpl, second_svc) = rng.choice(pairs)
        first_service = "api-gateway" if first_svc == "api-gateway" else svc
        second_service = svc if second_svc == "{svc}" else second_svc
        events.append(
            (
                offset,
                make_log(
                    first_service,
                    "ERROR",
                    first_tpl.format(svc=svc),
                    response_time_ms=round(rng.uniform(350, 900), 1),
                    request_id=request_id,
                    trace_id=trace_id,
                    environment=env,
                    simulation_id=sim_id,
                    metadata={"synthetic": True, "scenario": scenario.key},
                ),
            )
        )
        events.append(
            (
                offset + 1.0,
                make_log(
                    second_service,
                    "ERROR",
                    second_tpl.format(svc=svc),
                    response_time_ms=round(rng.uniform(350, 900), 1),
                    request_id=request_id,
                    trace_id=trace_id,
                    environment=env,
                    simulation_id=sim_id,
                    metadata={"synthetic": True, "scenario": scenario.key},
                ),
            )
        )
        offset += 12.0
    return events


_FAILURE_BUILDERS = {
    "database_connection_failure": _db_failure_events,
    "api_latency_spike": _latency_events,
    "authentication_failure": _auth_events,
    "service_error_spike": _error_spike_events,
    "service_communication_failure": _communication_events,
}


def build_failure_schedule(
    scenario: Scenario,
    duration_seconds: float,
    rng: random.Random,
    target_service: Optional[str] = None,
    environment: str = "simulation",
    simulation_id: Optional[int] = None,
) -> list[tuple[float, LogDict]]:
    """Build the ordered failure events for a scenario.

    Returns ``(offset_seconds, log)`` pairs sorted by offset. Offsets start
    after :data:`DEFAULT_ONSET_SECONDS` so observers can see healthy traffic
    before the failure begins.
    """
    builder = _FAILURE_BUILDERS.get(scenario.key)
    if builder is None:
        return []
    target = target_service or scenario.target_service
    sim_id = simulation_id or 0
    events = builder(scenario, duration_seconds, target, environment, sim_id, rng)
    events.sort(key=lambda item: item[0])
    return events
