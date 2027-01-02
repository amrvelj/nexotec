"""The people's holidays during Betriebsferien (FR-Z-27; KAN-1882). The closure itself is platform's, in
Verwaltung; this tells who is away, so it is people's data: a manager's alone, and never a Nexotec
account's (`refuse_staff_at_work`; in a support session 404 as well)."""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.errors import ForbiddenError, NotFoundError
from app.core.idempotent_route import IdempotentRoute
from app.core.permissions import require_write
from app.db import get_db
from app.worktime.api.guard import BASE, refuse_staff_at_work
from app.worktime.schemas.absences import WorktimeAbsenceChoice
from app.worktime.schemas.closure_holidays import (
    WorktimeClosureHolidays,
    WorktimeClosureHolidaysWithdrawn,
    WorktimeClosureHolidaysWrite,
    WorktimeClosurePerson,
    WorktimeClosurePersonLeft,
)
from app.worktime.services import closure_holidays as service
from app.worktime.services.absence_rights import Actor
from app.worktime.services.starting_set import SICKNESS, ensure_starting_set
from app.worktime.services.viewers import viewer_of


def managers_only(
    principal: Principal = Depends(require_write("team_time")), db: Session = Depends(get_db)
) -> Principal:
    viewer = viewer_of(db, principal, people=())
    if viewer.is_staff:
        raise NotFoundError("Not found.")
    if not viewer.is_manager:
        raise ForbiddenError("Only a manager enters the holidays of a closure.")
    return principal


router = APIRouter(
    tags=["worktime"], route_class=IdempotentRoute, dependencies=[Depends(refuse_staff_at_work)]
)

_HOLIDAYS = f"{BASE}/closures/{{closure_id}}/holidays"


def _actor(principal: Principal) -> Actor:
    return Actor(user_id=principal.user_id, is_manager=True)


def _read(db: Session, *, dealership_id: uuid.UUID, closure_id: uuid.UUID) -> WorktimeClosureHolidays:
    found = service.holidays_of(db, dealership_id=dealership_id, closure_id=closure_id)
    return WorktimeClosureHolidays(
        closure_id=found.closure.closure_id,
        name=found.closure.name,
        first_day=found.closure.first_day,
        last_day=found.closure.last_day,
        location_label=found.location_label,
        category_id=found.proposed.id if found.proposed is not None else None,
        categories=[
            WorktimeAbsenceChoice(
                id=row.id,
                name=row.name,
                name_translations=row.name_translations or {},
                colour=row.colour,
                needs_approval=row.needs_approval,
                takes_holiday_days=row.takes_holiday_days,
                is_sickness=row.seed_code == SICKNESS,
            )
            for row in found.categories
        ],
        people=[
            WorktimeClosurePerson(
                user_id=person.user_id,
                user_label=person.user_label,
                days=person.days,
                state=person.state,
                absence_id=person.absence.id if person.absence is not None else None,
            )
            for person in found.people
        ],
    )


@router.get(_HOLIDAYS, response_model=WorktimeClosureHolidays)
def read_closure_holidays(
    dealership_id: uuid.UUID,
    closure_id: uuid.UUID,
    principal: Principal = Depends(managers_only),
    db: Session = Depends(get_db),
):
    """Who has how many holiday days during these Betriebsferien, and for whom they are entered. Betriebsferien
    that became an extra free day answer while holidays entered from them stand, naming only those people."""

    if ensure_starting_set(db, dealership_id=dealership_id):
        db.commit()
    return _read(db, dealership_id=dealership_id, closure_id=closure_id)


@router.post(_HOLIDAYS, response_model=WorktimeClosureHolidays)
def enter_closure_holidays(
    dealership_id: uuid.UUID,
    closure_id: uuid.UUID,
    body: WorktimeClosureHolidaysWrite,
    principal: Principal = Depends(managers_only),
    db: Session = Depends(get_db),
):
    """Enters the holidays of the people named, approved, or moves them to the closure's days of now. May be
    repeated. Who cannot be entered (`already_away`, `change_asked`) is left as they are; the answer shows
    it."""

    service.enter_holidays(
        db,
        dealership_id=dealership_id,
        closure_id=closure_id,
        actor=_actor(principal),
        category_id=body.category_id,
        user_ids=body.user_ids,
    )
    db.commit()
    return _read(db, dealership_id=dealership_id, closure_id=closure_id)


@router.post(f"{_HOLIDAYS}/withdrawal", response_model=WorktimeClosureHolidaysWithdrawn)
def withdraw_closure_holidays(
    dealership_id: uuid.UUID,
    closure_id: uuid.UUID,
    principal: Principal = Depends(managers_only),
    db: Session = Depends(get_db),
):
    """Cancels the holidays entered from this closure, before it is deleted or after."""

    found = service.withdraw_holidays(
        db, dealership_id=dealership_id, closure_id=closure_id, actor=_actor(principal)
    )
    answer = WorktimeClosureHolidaysWithdrawn(
        withdrawn=found.count,
        left=[WorktimeClosurePersonLeft(user_id=row.user_id, user_label=row.user_label) for row in found.left],
    )
    db.commit()
    return answer
