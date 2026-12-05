"""Failure Simulation & Recovery Lab endpoints."""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from backend import models, schemas
from backend.database import get_db
from backend.security import require_api_key
from backend.services import simulation_manager

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/simulations", tags=["simulations"])


def _handle(err: simulation_manager.SimulationError) -> HTTPException:
    return HTTPException(status_code=err.status_code, detail=str(err))


@router.get("/scenarios", response_model=list[schemas.ScenarioOut])
def get_scenarios() -> list[schemas.ScenarioOut]:
    """List every supported failure scenario."""
    return simulation_manager.list_scenarios()


@router.post(
    "/start",
    response_model=schemas.SimulationOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_api_key)],
)
def start_simulation(
    payload: schemas.SimulationStartIn, db: Session = Depends(get_db)
) -> models.Simulation:
    """Start a controlled failure experiment."""
    try:
        return simulation_manager.start_simulation(db, payload)
    except simulation_manager.SimulationError as exc:
        raise _handle(exc)


@router.post(
    "/{simulation_id}/stop",
    response_model=schemas.SimulationOut,
    dependencies=[Depends(require_api_key)],
)
def stop_simulation(simulation_id: int, db: Session = Depends(get_db)) -> models.Simulation:
    """Stop an experiment and begin recovery verification."""
    try:
        return simulation_manager.stop_simulation(db, simulation_id)
    except simulation_manager.SimulationError as exc:
        raise _handle(exc)


@router.get("", response_model=list[schemas.SimulationOut])
def list_simulations(
    db: Session = Depends(get_db),
    sim_status: Optional[str] = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[models.Simulation]:
    """Return experiment history, newest first."""
    stmt = select(models.Simulation)
    if sim_status:
        stmt = stmt.where(models.Simulation.status == sim_status.strip().upper())
    stmt = stmt.order_by(models.Simulation.started_at.desc()).limit(limit)
    return list(db.execute(stmt).scalars())


@router.get("/{simulation_id}", response_model=schemas.SimulationDetail)
def get_simulation(simulation_id: int, db: Session = Depends(get_db)) -> schemas.SimulationDetail:
    """Return experiment detail including its incidents and derived result."""
    simulation = db.execute(
        select(models.Simulation)
        .options(
            joinedload(models.Simulation.incidents),
            joinedload(models.Simulation.experiment_result),
        )
        .where(models.Simulation.id == simulation_id)
    ).unique().scalar_one_or_none()
    if simulation is None:
        raise HTTPException(status_code=404, detail=f"Simulation {simulation_id} not found.")

    return schemas.SimulationDetail(
        **schemas.SimulationOut.model_validate(simulation).model_dump(),
        incidents=[schemas.IncidentOut.model_validate(i) for i in simulation.incidents],
        result=schemas.ExperimentResultOut.model_validate(simulation.experiment_result)
        if simulation.experiment_result
        else None,
    )


@router.get("/{simulation_id}/results", response_model=schemas.ExperimentResultOut)
def get_simulation_results(
    simulation_id: int, db: Session = Depends(get_db)
) -> models.ExperimentResult:
    """Return detection / recovery metrics for a finished experiment."""
    simulation = db.get(models.Simulation, simulation_id)
    if simulation is None:
        raise HTTPException(status_code=404, detail=f"Simulation {simulation_id} not found.")

    result = db.execute(
        select(models.ExperimentResult).where(
            models.ExperimentResult.simulation_id == simulation_id
        )
    ).scalar_one_or_none()
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Simulation {simulation_id} has no results yet "
                f"(current status: {simulation.status})."
            ),
        )
    return result
