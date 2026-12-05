"""Pydantic request and response models for the CloudLog Lens API."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

LogLevel = Literal["INFO", "WARN", "ERROR"]
Severity = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
IncidentStatus = Literal["OPEN", "ACKNOWLEDGED", "RESOLVED"]


# ---------------------------------------------------------------------------
# Logs
# ---------------------------------------------------------------------------
class LogBase(BaseModel):
    """Shared log fields."""

    timestamp: datetime
    service_name: str = Field(min_length=1, max_length=100)
    log_level: str = Field(default="INFO")
    message: str = Field(min_length=1, max_length=4000)
    request_id: Optional[str] = Field(default=None, max_length=64)
    trace_id: Optional[str] = Field(default=None, max_length=64)
    response_time_ms: Optional[float] = Field(default=None, ge=0, le=600_000)
    environment: str = Field(default="development", max_length=32)
    simulation_id: Optional[int] = Field(default=None, ge=1)
    metadata_json: Optional[dict[str, Any]] = None

    @field_validator("log_level", mode="before")
    @classmethod
    def _normalise_level(cls, value: Any) -> Any:
        """Accept lower-case levels from external senders."""
        if isinstance(value, str):
            value = value.strip().upper()
            if value == "WARNING":
                value = "WARN"
        return value

    @field_validator("service_name", "message", mode="before")
    @classmethod
    def _strip_text(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip()
        return value

    @field_validator("timestamp", mode="before")
    @classmethod
    def _default_timestamp(cls, value: Any) -> Any:
        """Allow clients to omit the timestamp entirely."""
        if value is None or value == "":
            return datetime.now(timezone.utc).replace(tzinfo=None)
        return value


class LogCreate(LogBase):
    """A single log record submitted to ``POST /api/logs``."""


class LogOut(LogBase):
    """A stored log record as returned by the API."""

    id: int

    model_config = ConfigDict(from_attributes=True)


class LogBatchIn(BaseModel):
    """Payload for ``POST /api/logs/batch``."""

    logs: list[LogCreate] = Field(min_length=1, max_length=1000)


class LogBatchOut(BaseModel):
    """Summary returned after batch ingestion."""

    inserted: int
    incidents_detected: list[int] = Field(default_factory=list)


class LogPage(BaseModel):
    """Paginated log listing."""

    items: list[LogOut]
    total: int
    page: int
    page_size: int


class IncidentPage(BaseModel):
    """Paginated incident listing."""

    items: list["IncidentOut"]
    total: int
    page: int
    page_size: int


# ---------------------------------------------------------------------------
# Incidents
# ---------------------------------------------------------------------------
class IncidentOut(BaseModel):
    """Incident as shown in list views."""

    id: int
    title: str
    description: str
    severity: str
    category: str
    affected_service: str
    status: str
    first_seen_at: datetime
    detected_at: datetime
    acknowledged_at: Optional[datetime] = None
    resolved_at: Optional[datetime] = None
    last_seen_at: Optional[datetime] = None
    simulation_id: Optional[int] = None
    detection_method: str
    related_event_count: int
    probable_cause: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class IncidentDetail(IncidentOut):
    """Incident with its supporting evidence."""

    supporting_logs: list[LogOut] = Field(default_factory=list)
    related_trace_ids: list[str] = Field(default_factory=list)
    suggested_actions: list[str] = Field(default_factory=list)
    alerts: list["AlertOut"] = Field(default_factory=list)


class IncidentPatch(BaseModel):
    """Status transition payload for ``PATCH /api/incidents/{id}``."""

    status: IncidentStatus


class AlertOut(BaseModel):
    """Notification attempt for an incident."""

    id: int
    incident_id: int
    notification_channel: str
    notification_status: str
    message: str
    sent_at: Optional[datetime] = None
    error_message: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class TimelineEvent(BaseModel):
    """One entry in an incident timeline."""

    timestamp: datetime
    event_type: str
    description: str
    log_id: Optional[int] = None


class TimelineOut(BaseModel):
    """Ordered incident timeline."""

    incident_id: int
    events: list[TimelineEvent]


# ---------------------------------------------------------------------------
# Simulations
# ---------------------------------------------------------------------------
class ScenarioOut(BaseModel):
    """A selectable failure scenario."""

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


class SimulationStartIn(BaseModel):
    """Payload for ``POST /api/simulations/start``."""

    scenario_key: str = Field(min_length=1, max_length=80)
    duration_seconds: Optional[int] = Field(default=None, ge=5, le=900)
    target_service: Optional[str] = Field(default=None, max_length=100)
    environment: str = Field(default="simulation", max_length=32)


class SimulationOut(BaseModel):
    """Experiment record as returned by the API."""

    id: int
    scenario_key: str
    scenario_name: str
    target_service: str
    description: str
    severity: str
    status: str
    started_at: datetime
    stopped_at: Optional[datetime] = None
    expected_detection_condition: str
    recovery_status: str
    configuration_json: Optional[dict[str, Any]] = None
    generated_log_count: int
    verified_recovery_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class SimulationDetail(SimulationOut):
    """Experiment detail including incidents and the derived result row."""

    incidents: list[IncidentOut] = Field(default_factory=list)
    result: Optional["ExperimentResultOut"] = None


class ExperimentResultOut(BaseModel):
    """Derived metrics for a finished experiment."""

    id: int
    simulation_id: int
    incident_id: Optional[int] = None
    detection_time_seconds: Optional[float] = None
    recovery_time_seconds: Optional[float] = None
    expected_incident_count: int
    detected_incident_count: int
    false_positive_count: int
    detection_rate: float
    recovery_verified: bool
    experiment_status: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------
class ServiceHealth(BaseModel):
    """Health summary for one service."""

    service_name: str
    total_logs: int
    info_count: int
    warn_count: int
    error_count: int
    error_rate: float
    avg_response_time_ms: Optional[float] = None
    max_response_time_ms: Optional[float] = None
    open_incidents: int
    status: str


class OverviewOut(BaseModel):
    """Executive overview counters."""

    total_logs: int
    info_count: int
    warn_count: int
    error_count: int
    open_incidents: int
    acknowledged_incidents: int
    resolved_incidents: int
    active_simulations: int
    total_incidents: int
    services: list[ServiceHealth]
    generated_at: datetime


class TimelinePoint(BaseModel):
    """One bucket of the metrics time series."""

    bucket: datetime
    total_logs: int
    error_logs: int
    warn_logs: int
    info_logs: int


class TimelineOutMetrics(BaseModel):
    """Time-series response."""

    points: list[TimelinePoint]
    granularity: str


class ExperimentAggregate(BaseModel):
    """Aggregated experiment performance per scenario."""

    scenario_name: str
    experiment_count: int
    avg_detection_time_seconds: Optional[float] = None
    avg_recovery_time_seconds: Optional[float] = None
    avg_detection_rate: Optional[float] = None
    total_false_positives: int
    recovery_verified_count: int


class ExperimentSummary(BaseModel):
    """Aggregated performance across every finished experiment."""

    total_experiments: int
    avg_mttd_seconds: Optional[float] = None
    avg_mttr_seconds: Optional[float] = None
    avg_detection_rate: Optional[float] = None
    total_false_positives: int
    recovery_verified_count: int
    by_scenario: list[ExperimentAggregate]


class HealthOut(BaseModel):
    """Response for ``GET /health``."""

    status: str
    database: str
    version: str
    environment: str


for _model in (IncidentDetail, IncidentPage, SimulationDetail):
    _model.model_rebuild()
