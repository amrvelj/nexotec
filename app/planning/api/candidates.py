"""Whom a booking at a given time could take (KAN-1874; ADR-522 (4), (5)). Behind the gates of the planner's day
(`api/bookings.py`): the module `aftersales` (404), the workshop's read setting and the matrix row `planner`.
It says that somebody has asked for an absence only to who may write the planner, and never why."""

import datetime as dt
import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.idempotent_route import IdempotentRoute
from app.core.permissions import ModuleCode, ReadModule, require_entitlement, require_module_read, require_read
from app.db import get_db
from app.planning.api.resources import guard
from app.planning.schemas.bookings import PlannerCandidatesRead
from app.planning.services.absence_labels import plans_people
from app.planning.services.candidates import candidates

router = APIRouter(
    tags=["planner"],
    route_class=IdempotentRoute,
    dependencies=[Depends(require_entitlement(ModuleCode.AFTERSALES)), Depends(require_module_read(ReadModule.WORKSHOP))],
)


@router.get("/dealerships/{dealership_id}/planning/candidates", response_model=PlannerCandidatesRead)
def get_candidates(
    dealership_id: uuid.UUID,
    location_id: uuid.UUID = Query(alias="locationId"),
    starts_at: dt.datetime = Query(alias="startsAt"),
    ends_at: dt.datetime = Query(alias="endsAt"),
    principal: Principal = Depends(require_read("planner")),
    db: Session = Depends(get_db),
):
    """The location's people who can be booked for the whole of `[startsAt, endsAt)`, at most seven days, without a
    warning about them: not away, not blocked, not outside their working hours. An absence that is only asked for
    leaves the person in, with a hint."""

    guard(db, dealership_id, principal)
    found = candidates(
        db,
        dealership_id=dealership_id,
        location_id=location_id,
        starts_at=starts_at,
        ends_at=ends_at,
        plans_people=plans_people(db, principal),
    )
    return PlannerCandidatesRead.model_validate({"items": found})
