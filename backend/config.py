"""Application configuration loaded from environment variables.

Every threshold used by the incident detection engine is configurable here so
experiments can be tuned without editing application code.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _read_str(name: str, default: str = "") -> str:
    """Read a string environment variable, treating an empty value as unset."""
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return default
    return value.strip()


def _read_int(name: str, default: int) -> int:
    """Read an integer environment variable, falling back on bad input."""
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _read_float(name: str, default: float) -> float:
    """Read a float environment variable, falling back on bad input."""
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _read_bool(name: str, default: bool) -> bool:
    """Read a boolean environment variable (1/true/yes/on)."""
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _read_list(name: str, default: str) -> list[str]:
    """Read a comma separated environment variable into a list."""
    raw = _read_str(name, default)
    return [item.strip() for item in raw.split(",") if item.strip()]


@dataclass
class Settings:
    """Runtime settings for the CloudLog Lens backend."""

    # --- Core -------------------------------------------------------------
    database_url: str = "sqlite:///./cloudlog.db"
    environment: str = "development"
    app_version: str = "1.0.0"
    log_level: str = "INFO"

    # --- Security ---------------------------------------------------------
    ingest_api_key: str = ""
    cors_origins: list[str] = field(default_factory=lambda: ["*"])

    # --- Notifications ----------------------------------------------------
    discord_webhook_url: str = ""
    discord_timeout_seconds: float = 10.0
    alert_cooldown_seconds: int = 600

    # --- Ingestion --------------------------------------------------------
    max_batch_size: int = 500
    request_timeout_seconds: int = 30

    # --- Detection thresholds --------------------------------------------
    # Rule 1: error spike
    error_spike_threshold: int = 10
    error_spike_window_seconds: int = 60
    # Rule 2: high latency
    high_latency_threshold_ms: float = 1000.0
    latency_breach_threshold: int = 3
    latency_window_seconds: int = 60
    # Rule 3: authentication anomaly
    auth_failure_threshold: int = 5
    auth_failure_window_seconds: int = 30
    # Rule 4: database failure
    db_failure_threshold: int = 3
    db_failure_window_seconds: int = 60
    # Rule 5: correlated trace errors
    trace_error_threshold: int = 2

    # --- Incident grouping -------------------------------------------------
    incident_grouping_window_seconds: int = 300

    # --- Simulation --------------------------------------------------------
    default_simulation_duration_seconds: int = 60
    max_simulation_duration_seconds: int = 900
    # Observation window of normal traffic used to prove recovery.
    recovery_observation_seconds: float = 15.0
    # A failure condition must stay below this many hits during the window.
    recovery_error_limit: int = 2
    recovery_check_window_seconds: int = 120
    simulation_max_concurrent: int = 1


def load_settings() -> Settings:
    """Build a :class:`Settings` object from the current environment."""
    return Settings(
        database_url=_read_str("DATABASE_URL", "sqlite:///./cloudlog.db"),
        environment=_read_str("ENVIRONMENT", "development"),
        app_version=_read_str("APP_VERSION", "1.0.0"),
        log_level=_read_str("LOG_LEVEL", "INFO"),
        ingest_api_key=_read_str("INGEST_API_KEY", ""),
        cors_origins=_read_list("CORS_ORIGINS", "*"),
        discord_webhook_url=_read_str("DISCORD_WEBHOOK_URL", ""),
        discord_timeout_seconds=_read_float("DISCORD_TIMEOUT_SECONDS", 10.0),
        alert_cooldown_seconds=_read_int("ALERT_COOLDOWN_SECONDS", 600),
        max_batch_size=_read_int("MAX_BATCH_SIZE", 500),
        request_timeout_seconds=_read_int("REQUEST_TIMEOUT_SECONDS", 30),
        error_spike_threshold=_read_int("ERROR_SPIKE_THRESHOLD", 10),
        error_spike_window_seconds=_read_int("ERROR_SPIKE_WINDOW_SECONDS", 60),
        high_latency_threshold_ms=_read_float("HIGH_LATENCY_THRESHOLD_MS", 1000.0),
        latency_breach_threshold=_read_int("LATENCY_BREACH_THRESHOLD", 3),
        latency_window_seconds=_read_int("LATENCY_WINDOW_SECONDS", 60),
        auth_failure_threshold=_read_int("AUTH_FAILURE_THRESHOLD", 5),
        auth_failure_window_seconds=_read_int("AUTH_FAILURE_WINDOW_SECONDS", 30),
        db_failure_threshold=_read_int("DB_FAILURE_THRESHOLD", 3),
        db_failure_window_seconds=_read_int("DB_FAILURE_WINDOW_SECONDS", 60),
        trace_error_threshold=_read_int("TRACE_ERROR_THRESHOLD", 2),
        incident_grouping_window_seconds=_read_int("INCIDENT_GROUPING_WINDOW_SECONDS", 300),
        default_simulation_duration_seconds=_read_int("DEFAULT_SIMULATION_DURATION_SECONDS", 60),
        max_simulation_duration_seconds=_read_int("MAX_SIMULATION_DURATION_SECONDS", 900),
        recovery_observation_seconds=_read_float("RECOVERY_OBSERVATION_SECONDS", 15.0),
        recovery_error_limit=_read_int("RECOVERY_ERROR_LIMIT", 2),
        recovery_check_window_seconds=_read_int("RECOVERY_CHECK_WINDOW_SECONDS", 120),
        simulation_max_concurrent=_read_int("SIMULATION_MAX_CONCURRENT", 1),
    )


#: Process wide settings object. Tests mutate attributes directly.
settings = load_settings()
