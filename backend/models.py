"""SQLAlchemy models for CloudLog Lens.

The schema is deliberately small and index-heavy because the dashboard runs
frequent filtered time-range queries. All relationships use proper foreign
keys and work on both SQLite and PostgreSQL.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database import Base, utcnow

# ---------------------------------------------------------------------------
# Association table: evidence logs linked to an incident
# ---------------------------------------------------------------------------
incident_logs = Table(
    "incident_logs",
    Base.metadata,
    Column("incident_id", Integer, ForeignKey("incidents.id", ondelete="CASCADE"), primary_key=True),
    Column("log_id", Integer, ForeignKey("logs.id", ondelete="CASCADE"), primary_key=True),
    Column("linked_at", DateTime, nullable=False, default=utcnow),
)


class Log(Base):
    """A single application log event."""

    __tablename__ = "logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    service_name: Mapped[str] = mapped_column(String(100), nullable=False)
    log_level: Mapped[str] = mapped_column(String(10), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    request_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    trace_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    response_time_ms: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    environment: Mapped[str] = mapped_column(String(32), nullable=False, default="development")
    simulation_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("simulations.id", ondelete="SET NULL"), nullable=True
    )
    metadata_json: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)

    simulation: Mapped[Optional[Simulation]] = relationship(back_populates="logs")

    __table_args__ = (
        Index("ix_logs_timestamp", "timestamp"),
        Index("ix_logs_service_name", "service_name"),
        Index("ix_logs_log_level", "log_level"),
        Index("ix_logs_request_id", "request_id"),
        Index("ix_logs_trace_id", "trace_id"),
        Index("ix_logs_simulation_id", "simulation_id"),
        Index("ix_logs_service_timestamp", "service_name", "timestamp"),
        Index("ix_logs_level_timestamp", "log_level", "timestamp"),
        Index("ix_logs_simulation_timestamp", "simulation_id", "timestamp"),
        Index("ix_logs_service_level_timestamp", "service_name", "log_level", "timestamp"),
    )


class Simulation(Base):
    """A controlled failure experiment."""

    __tablename__ = "simulations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scenario_name: Mapped[str] = mapped_column(String(120), nullable=False)
    target_service: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    severity: Mapped[str] = mapped_column(String(20), nullable=False, default="HIGH")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="RUNNING")
    started_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    stopped_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    expected_detection_condition: Mapped[str] = mapped_column(Text, nullable=False, default="")
    recovery_status: Mapped[str] = mapped_column(String(30), nullable=False, default="PENDING")
    configuration_json: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
    generated_log_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    verified_recovery_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    scenario_key: Mapped[str] = mapped_column(String(80), nullable=False, default="")

    __table_args__ = (
        Index("ix_simulations_started_at", "started_at"),
        Index("ix_simulations_status", "status"),
        Index("ix_simulations_target_service", "target_service"),
        Index("ix_simulations_scenario_name", "scenario_name"),
    )

    incidents: Mapped[list["Incident"]] = relationship(back_populates="simulation")
    logs: Mapped[list[Log]] = relationship(back_populates="simulation")
    experiment_result: Mapped[Optional["ExperimentResult"]] = relationship(
        back_populates="simulation", uselist=False
    )


class Incident(Base):
    """A grouped, deduplicated detection produced by the rule engine."""

    __tablename__ = "incidents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    severity: Mapped[str] = mapped_column(String(20), nullable=False, default="MEDIUM")
    category: Mapped[str] = mapped_column(String(50), nullable=False, default="OTHER")
    affected_service: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="OPEN")
    first_seen_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    detected_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    acknowledged_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    last_seen_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    simulation_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("simulations.id", ondelete="SET NULL"), nullable=True
    )
    detection_method: Mapped[str] = mapped_column(String(80), nullable=False, default="rule")
    related_event_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    probable_cause: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index("ix_incidents_first_seen_at", "first_seen_at"),
        Index("ix_incidents_detected_at", "detected_at"),
        Index("ix_incidents_severity", "severity"),
        Index("ix_incidents_status", "status"),
        Index("ix_incidents_affected_service", "affected_service"),
        Index("ix_incidents_simulation_id", "simulation_id"),
        Index("ix_incidents_service_status", "affected_service", "status"),
    )

    simulation: Mapped[Optional[Simulation]] = relationship(back_populates="incidents")
    alerts: Mapped[list["Alert"]] = relationship(
        back_populates="incident", cascade="all, delete-orphan"
    )
    evidence_logs: Mapped[list[Log]] = relationship(secondary=incident_logs)


class Alert(Base):
    """Notification attempt for an incident (Discord or disabled)."""

    __tablename__ = "alerts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    incident_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False
    )
    notification_channel: Mapped[str] = mapped_column(String(40), nullable=False, default="discord")
    notification_status: Mapped[str] = mapped_column(String(20), nullable=False, default="PENDING")
    message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index("ix_alerts_incident_id", "incident_id"),
        Index("ix_alerts_notification_status", "notification_status"),
        Index("ix_alerts_sent_at", "sent_at"),
    )

    incident: Mapped[Incident] = relationship(back_populates="alerts")


class ExperimentResult(Base):
    """Derived performance metrics for one finished simulation."""

    __tablename__ = "experiment_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    simulation_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("simulations.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    incident_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("incidents.id", ondelete="SET NULL"), nullable=True
    )
    detection_time_seconds: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    recovery_time_seconds: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    expected_incident_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    detected_incident_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    false_positive_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    detection_rate: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    recovery_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    experiment_status: Mapped[str] = mapped_column(String(40), nullable=False, default="PENDING")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    __table_args__ = (
        Index("ix_experiment_results_simulation_id", "simulation_id"),
        Index("ix_experiment_results_created_at", "created_at"),
        Index("ix_experiment_results_experiment_status", "experiment_status"),
    )

    simulation: Mapped[Simulation] = relationship(back_populates="experiment_result")
