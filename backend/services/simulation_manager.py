"""Failure Simulation & Recovery Lab controller.

The manager starts and stops controlled experiments entirely through the API,
so hosted deployments never depend on a permanently running external
simulator process.

Safety notes:

* Only synthetic log events are generated. No OS process is terminated, no
  network interface is blocked and no real database is damaged.
* Each experiment runs on a single, bounded background thread that walks a
  pre-computed event schedule - there is no uncontrolled generation loop.
* After a stop request the engine keeps emitting *healthy* traffic for a
  configurable observation window and only then verifies recovery.
"""
from __future__ import annotations

import logging
import random
import threading
import time
from datetime import datetime
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend import database, models
from backend.config import settings
from backend.schemas import SimulationStartIn
from backend.services import incident_detector, log_processor
from simulator import scenarios as scenario_defs
from simulator import simulation_engine as engine

logger = logging.getLogger(__name__)

#: Convenience alias - ``utcnow`` is a pure helper and never rebound.
utcnow = database.utcnow


class SimulationError(Exception):
    """Domain error raised for invalid simulation state transitions."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


# ---------------------------------------------------------------------------
# Queries / serialisation helpers
# ---------------------------------------------------------------------------
_active_runs: dict[int, threading.Event] = {}
_threads: dict[int, threading.Thread] = {}
_lock = threading.Lock()


def list_scenarios() -> list[dict]:
    """Return every selectable scenario as plain dictionaries."""
    return [scenario.to_dict() for scenario in scenario_defs.all_scenarios()]


def active_simulation_count(db: Session) -> int:
    """Count experiments that have not finished yet."""
    return db.execute(
        select(func.count(models.Simulation.id)).where(
            models.Simulation.status.in_(["RUNNING", "STOPPING"])
        )
    ).scalar_one()


def get_simulation(db: Session, simulation_id: int) -> models.Simulation:
    """Fetch an experiment or raise a 404 style error."""
    simulation = db.get(models.Simulation, simulation_id)
    if simulation is None:
        raise SimulationError(f"Simulation {simulation_id} not found", status_code=404)
    return simulation


# ---------------------------------------------------------------------------
# Lifecycle
# ---------------------------------------------------------------------------
def start_simulation(db: Session, payload: SimulationStartIn) -> models.Simulation:
    """Create an experiment record and launch its bounded worker thread."""
    try:
        scenario = scenario_defs.get_scenario(payload.scenario_key)
    except KeyError:
        raise SimulationError(
            f"Unknown scenario '{payload.scenario_key}'. "
            f"Available: {', '.join(scenario_defs.SCENARIOS)}",
            status_code=404,
        )

    running = active_simulation_count(db)
    if running >= settings.simulation_max_concurrent:
        raise SimulationError(
            "Another simulation is already running. Stop it before starting a new one.",
            status_code=409,
        )

    target_service = (payload.target_service or scenario.target_service).strip()
    if scenario.configurable_target is False and payload.target_service:
        if payload.target_service.strip() != scenario.target_service:
            raise SimulationError(
                f"Scenario '{scenario.key}' always targets {scenario.target_service}.",
                status_code=422,
            )

    duration = payload.duration_seconds or scenario.default_duration_seconds
    duration = max(5, min(duration, settings.max_simulation_duration_seconds))

    simulation = models.Simulation(
        scenario_name=scenario.name,
        scenario_key=scenario.key,
        target_service=target_service,
        description=scenario.description,
        severity=scenario.severity,
        status="RUNNING",
        started_at=utcnow(),
        expected_detection_condition=scenario.expected_detection_condition,
        recovery_status="PENDING",
        configuration_json={
            "scenario_key": scenario.key,
            "duration_seconds": duration,
            "target_service": target_service,
            "environment": payload.environment,
            "baseline_rate_per_second": scenario.baseline_rate_per_second,
        },
        generated_log_count=0,
    )
    db.add(simulation)
    db.commit()
    db.refresh(simulation)

    stop_event = threading.Event()
    with _lock:
        _active_runs[simulation.id] = stop_event

    thread = threading.Thread(
        target=_run_simulation,
        args=(simulation.id,),
        name=f"simulation-{simulation.id}",
        daemon=True,
    )
    with _lock:
        _threads[simulation.id] = thread
    thread.start()
    logger.info(
        "Started simulation %s (%s -> %s)", simulation.id, scenario.key, target_service
    )
    return simulation


def stop_simulation(db: Session, simulation_id: int) -> models.Simulation:
    """Request a stop; the worker then performs recovery verification."""
    simulation = get_simulation(db, simulation_id)
    if simulation.status not in ("RUNNING", "STOPPING"):
        raise SimulationError(
            f"Simulation {simulation_id} is already {simulation.status.lower()}.",
            status_code=409,
        )

    simulation.status = "STOPPING"
    simulation.stopped_at = utcnow()
    db.commit()
    db.refresh(simulation)

    with _lock:
        event = _active_runs.get(simulation_id)
    if event is not None:
        event.set()
    logger.info("Stop requested for simulation %s", simulation_id)
    return simulation


# ---------------------------------------------------------------------------
# Worker thread
# ---------------------------------------------------------------------------
def _consume_schedule(
    db: Session,
    simulation: models.Simulation,
    schedule: list[tuple[float, dict]],
    start_monotonic: float,
    stop_event: Optional[threading.Event] = None,
) -> bool:
    """Ingest a schedule in real time.

    Returns ``False`` when the run was interrupted by a stop request.
    """
    index = 0
    total = len(schedule)
    while index < total:
        if stop_event is not None and stop_event.is_set():
            return False

        offset, _ = schedule[index]
        due_at = start_monotonic + offset
        remaining = due_at - time.monotonic()
        if remaining > 0:
            wait_for = min(remaining, 0.2)
            if stop_event is not None:
                if stop_event.wait(wait_for):
                    return False
            else:
                time.sleep(wait_for)
            continue

        due: list[dict] = []
        while index < total and start_monotonic + schedule[index][0] <= time.monotonic():
            due.append(schedule[index][1])
            index += 1
        if not due:
            continue

        now = utcnow()
        for log in due:
            log["timestamp"] = now
        result = log_processor.ingest_logs(db, due)
        simulation.generated_log_count += len(result.logs)
        db.commit()
    return True


def _verify_recovery(
    db: Session,
    simulation: models.Simulation,
    scenario: scenario_defs.Scenario,
    target_service: str,
    since: datetime,
) -> tuple[bool, int]:
    """Check that the injected failure condition has cleared.

    Recovery is only claimed when the failure signature stays below its
    threshold during the post-stop observation window.
    """
    if scenario.category == scenario_defs.CATEGORY_HIGH_LATENCY:
        count = (
            db.execute(
                select(func.count(models.Log.id)).where(
                    models.Log.service_name == target_service,
                    models.Log.timestamp >= since,
                    models.Log.response_time_ms > settings.high_latency_threshold_ms,
                )
            ).scalar_one()
        )
    else:
        messages = list(
            db.execute(
                select(models.Log.message).where(
                    models.Log.service_name == target_service,
                    models.Log.log_level == "ERROR",
                    models.Log.timestamp >= since,
                )
            ).scalars()
        )
        if scenario.category in (
            scenario_defs.CATEGORY_ERROR_SPIKE,
            scenario_defs.CATEGORY_TRACE_CORRELATED,
        ):
            count = len(messages)
        else:
            count = sum(
                1
                for message in messages
                if incident_detector.classify_message(message) == scenario.category
            )

    return count <= settings.recovery_error_limit, int(count)


def _finalise(db: Session, simulation: models.Simulation) -> None:
    """Resolve recovery, compute the experiment metrics and close the run."""
    scenario = scenario_defs.get_scenario(simulation.scenario_key)
    stopped_at = simulation.stopped_at or utcnow()
    recovered, failure_count = _verify_recovery(
        db, simulation, scenario, simulation.target_service, stopped_at
    )
    now = utcnow()

    if recovered:
        simulation.recovery_status = "VERIFIED"
        simulation.verified_recovery_at = now
        open_incidents = db.execute(
            select(models.Incident).where(
                models.Incident.simulation_id == simulation.id,
                models.Incident.status != "RESOLVED",
            )
        ).scalars()
        for incident in open_incidents:
            incident.status = "RESOLVED"
            incident.resolved_at = now
    else:
        simulation.recovery_status = "FAILED"
        simulation.verified_recovery_at = None

    simulation.status = "STOPPED"

    incidents = list(
        db.execute(
            select(models.Incident).where(models.Incident.simulation_id == simulation.id)
        ).scalars()
    )
    detected = [i for i in incidents if i.category == scenario.category]
    detected.sort(key=lambda item: item.detected_at)

    detection_time: Optional[float] = None
    if detected:
        detection_time = max(
            0.0, (detected[0].detected_at - simulation.started_at).total_seconds()
        )

    recovery_time: Optional[float] = None
    if recovered and simulation.verified_recovery_at is not None:
        recovery_time = max(
            0.0, (simulation.verified_recovery_at - simulation.started_at).total_seconds()
        )

    expected = scenario.expected_incident_count
    detection_rate = round(len(detected) / expected * 100.0, 2) if expected else 0.0

    # False positives = incidents produced by baseline traffic (not linked to
    # the injected failure) while the experiment was running.
    false_positives = (
        db.execute(
            select(func.count(models.Incident.id)).where(
                models.Incident.simulation_id.is_(None),
                models.Incident.detected_at >= simulation.started_at,
                models.Incident.detected_at <= stopped_at,
            )
        ).scalar_one()
    )

    if not detected:
        experiment_status = "DETECTION_MISSED"
    elif not recovered:
        experiment_status = "RECOVERY_FAILED"
    else:
        experiment_status = "COMPLETED"

    existing = db.execute(
        select(models.ExperimentResult).where(
            models.ExperimentResult.simulation_id == simulation.id
        )
    ).scalar_one_or_none()
    if existing is None:
        existing = models.ExperimentResult(simulation_id=simulation.id)
        db.add(existing)

    existing.incident_id = detected[0].id if detected else None
    existing.detection_time_seconds = detection_time
    existing.recovery_time_seconds = recovery_time
    existing.expected_incident_count = expected
    existing.detected_incident_count = len(detected)
    existing.false_positive_count = int(false_positives)
    existing.detection_rate = detection_rate
    existing.recovery_verified = recovered
    existing.experiment_status = experiment_status
    existing.created_at = now

    db.commit()
    logger.info(
        "Simulation %s finished: status=%s detected=%s/%s mttd=%s recovery=%s (failures seen=%s)",
        simulation.id,
        experiment_status,
        len(detected),
        expected,
        detection_time,
        recovery_time,
        failure_count,
    )


def _run_simulation(simulation_id: int) -> None:
    """Worker thread: failure phase -> recovery phase -> metrics."""
    db = database.SessionLocal()
    try:
        with _lock:
            stop_event = _active_runs.get(simulation_id)

        simulation = db.get(models.Simulation, simulation_id)
        if simulation is None:
            return

        config = simulation.configuration_json or {}
        scenario = scenario_defs.get_scenario(
            config.get("scenario_key") or simulation.scenario_key
        )
        duration = float(config.get("duration_seconds", scenario.default_duration_seconds))
        target_service = config.get("target_service") or scenario.target_service
        environment = config.get("environment", "simulation")
        rng = random.Random(simulation_id * 104729 + int(time.time()))

        failure_schedule = engine.build_failure_schedule(
            scenario, duration, rng, target_service, environment, simulation.id
        )
        normal_schedule = engine.build_normal_schedule(
            duration,
            scenario.baseline_rate_per_second,
            rng,
            environment,
            simulation_id=simulation.id,
        )
        merged = sorted(failure_schedule + normal_schedule, key=lambda item: item[0])

        _consume_schedule(db, simulation, merged, time.monotonic(), stop_event)

        # --- enter recovery phase ---------------------------------------
        if simulation.status == "RUNNING":
            simulation.status = "STOPPING"
        if simulation.stopped_at is None:
            simulation.stopped_at = utcnow()
        db.commit()

        window = max(1.0, settings.recovery_observation_seconds)
        recovery_schedule = engine.build_normal_schedule(
            window, max(1.0, scenario.baseline_rate_per_second * 4), rng, environment
        )
        _consume_schedule(db, simulation, recovery_schedule, time.monotonic(), None)

        _finalise(db, simulation)
    except Exception:  # pragma: no cover - defensive logging path
        logger.exception("Simulation %s crashed", simulation_id)
        try:
            simulation = db.get(models.Simulation, simulation_id)
            if simulation is not None and simulation.status in ("RUNNING", "STOPPING"):
                simulation.status = "FAILED"
                simulation.stopped_at = simulation.stopped_at or utcnow()
                db.commit()
        except Exception:  # pragma: no cover
            logger.exception("Could not mark simulation %s as failed", simulation_id)
    finally:
        with _lock:
            _active_runs.pop(simulation_id, None)
            _threads.pop(simulation_id, None)
        db.close()


def wait_for_idle(timeout: float = 30.0) -> bool:
    """Block until every background experiment thread has finished.

    Used by the test suite so assertions run against settled data.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with _lock:
            threads = list(_threads.values())
        if not threads:
            return True
        for thread in threads:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            thread.join(timeout=remaining)
        time.sleep(0.05)
    with _lock:
        return not _threads
