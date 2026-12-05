"""Failure scenario definitions for CloudLog Lens.

This module is the single source of truth for the five supported failure
simulations. It is imported by both the FastAPI backend (to start experiments
through the API) and by the standalone simulator CLI.

Every scenario only *describes* the synthetic events to emit. Nothing in this
module touches the real host: no processes are killed, no sockets are blocked
and no databases are corrupted.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Any

# Failure categories understood by the incident detection engine.
CATEGORY_ERROR_SPIKE = "ERROR_SPIKE"
CATEGORY_HIGH_LATENCY = "HIGH_LATENCY"
CATEGORY_AUTH_FAILURE = "AUTH_FAILURE"
CATEGORY_DB_FAILURE = "DB_FAILURE"
CATEGORY_TRACE_CORRELATED = "TRACE_CORRELATED"

# Services simulated by the platform.
SERVICES = ("auth-service", "payment-service", "api-gateway")


@dataclass(frozen=True)
class Scenario:
    """Static description of one failure simulation scenario."""

    key: str
    name: str
    target_service: str
    description: str
    severity: str
    category: str
    expected_detection_condition: str
    expected_incident_count: int
    default_duration_seconds: int
    configurable_target: bool
    #: Normal (healthy) log rate maintained while the experiment runs so that
    #: recovery can be verified with real traffic afterwards.
    baseline_rate_per_second: float = 0.4

    def to_dict(self) -> dict[str, Any]:
        """Serialise the scenario for API responses."""
        return asdict(self)


SCENARIOS: dict[str, Scenario] = {
    "database_connection_failure": Scenario(
        key="database_connection_failure",
        name="Database Connection Failure",
        target_service="payment-service",
        description=(
            "Payment processing loses its database connection. Synthetic logs emit "
            "connection timeouts, failed payment requests and repeated pool-exhaustion "
            "messages so the detector must group them into a database incident."
        ),
        severity="CRITICAL",
        category=CATEGORY_DB_FAILURE,
        expected_detection_condition=(
            "At least 3 ERROR logs containing database connection/timeout messages "
            "from payment-service within a 60 second window."
        ),
        expected_incident_count=1,
        default_duration_seconds=90,
        configurable_target=False,
        baseline_rate_per_second=0.3,
    ),
    "api_latency_spike": Scenario(
        key="api_latency_spike",
        name="API Latency Spike",
        target_service="api-gateway",
        description=(
            "The API gateway suddenly becomes slow. Synthetic requests report "
            "response times far above the latency threshold together with slow-request "
            "warnings, producing a high-latency incident."
        ),
        severity="HIGH",
        category=CATEGORY_HIGH_LATENCY,
        expected_detection_condition=(
            "At least 3 requests above 1000 ms response time from api-gateway "
            "within a 60 second window."
        ),
        expected_incident_count=1,
        default_duration_seconds=90,
        configurable_target=False,
        baseline_rate_per_second=0.3,
    ),
    "authentication_failure": Scenario(
        key="authentication_failure",
        name="Authentication Failure",
        target_service="auth-service",
        description=(
            "Bursts of failed authentication attempts hit the auth service. Logs use "
            "synthetic identities only - no real credentials are generated or stored. "
            "The detector must group the repeated failures into one incident."
        ),
        severity="HIGH",
        category=CATEGORY_AUTH_FAILURE,
        expected_detection_condition=(
            "More than 5 authentication failure logs within a 30 second window."
        ),
        expected_incident_count=1,
        default_duration_seconds=90,
        configurable_target=False,
        baseline_rate_per_second=0.3,
    ),
    "service_error_spike": Scenario(
        key="service_error_spike",
        name="Service Error Spike",
        target_service="api-gateway",
        description=(
            "A sudden wave of HTTP 500 responses and unhandled application exceptions. "
            "The target service is configurable. The detector must raise a critical "
            "error-spike incident once the configured error threshold is crossed."
        ),
        severity="CRITICAL",
        category=CATEGORY_ERROR_SPIKE,
        expected_detection_condition=(
            "More than 10 ERROR logs within a 60 second window for the target service."
        ),
        expected_incident_count=1,
        default_duration_seconds=90,
        configurable_target=True,
        baseline_rate_per_second=0.3,
    ),
    "service_communication_failure": Scenario(
        key="service_communication_failure",
        name="Service Communication Failure",
        target_service="api-gateway",
        description=(
            "Service-to-service calls fail with connection-refused and request-timeout "
            "errors. Each failure pair shares one trace ID so the detector must "
            "correlate the events across services into a single incident."
        ),
        severity="HIGH",
        category=CATEGORY_TRACE_CORRELATED,
        expected_detection_condition=(
            "At least 2 ERROR logs sharing the same trace ID (correlated trace failures)."
        ),
        expected_incident_count=1,
        default_duration_seconds=90,
        configurable_target=False,
        baseline_rate_per_second=0.3,
    ),
}


def all_scenarios() -> list[Scenario]:
    """Return every supported scenario in a stable order."""
    return list(SCENARIOS.values())


def get_scenario(key: str) -> Scenario:
    """Look up a scenario by its key.

    Raises:
        KeyError: when the scenario key is unknown.
    """
    return SCENARIOS[key]
