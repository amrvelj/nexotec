"""«Kommen» and «Gehen» of the person signed in (FR-Z-01 to FR-Z-07; KAN-1876). Behind no module, and like every
people's route not for a Nexotec account; a support session acts for somebody and stamps for nobody."""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.errors import NotFoundError
from app.core.idempotent_route import IdempotentRoute
from app.core.permissions import may_write, require_read, require_write
from app.db import get_db
from app.worktime.api.guard import BASE, refuse_staff_at_work
from app.worktime.models.presence import PresenceSource
from app.worktime.schemas.presences import (
    WorktimeHours,
    WorktimeMissingEnd,
    WorktimeOpenPresence,
    WorktimePresenceShort,
    WorktimeStamped,
    WorktimeStampState,
    WorktimeStampWrite,
)
from app.worktime.services import stamps as service

router = APIRouter(
    tags=["worktime"], route_class=IdempotentRoute, dependencies=[Depends(refuse_staff_at_work)]
)

_STAMP = f"{BASE}/my-stamp"
_READ = require_read("own_time")
_WRITE = require_write("own_time")


def _refuse_support(principal: Principal) -> None:
    if principal.acting_for is not None:
        raise NotFoundError("Not found.")


def _state(db: Session, principal: Principal, dealership_id: uuid.UUID) -> WorktimeStampState:
    state = service.state_of(db, dealership_id=dealership_id, user_id=principal.user_id)
    # Whose role writes nothing (an auditor) is offered nothing.
    writes = may_write("own_time", roles=principal.roles, is_dealer_manager=principal.is_dealer_manager)
    return WorktimeStampState(
        stamps=state.stamps and writes,
        open=WorktimeOpenPresence(id=state.open.id, started_at=state.open.started_at) if state.open and writes else None,
        missing=[
            WorktimeMissingEnd(id=row.id, day=row.day, started_at=row.started_at, version=row.version)
            for row in state.missing
            if writes
        ],
        notice_due=state.notice_due and writes,
        hours_today=[WorktimeHours(starts_at=start, ends_at=end) for start, end in state.hours_today],
    )


@router.get(_STAMP, response_model=WorktimeStampState)
def read_my_stamp(dealership_id: uuid.UUID, principal: Principal = Depends(_READ), db: Session = Depends(get_db)):
    """What the button shows. Somebody who does not stamp gets `stamps: false`, not an error."""

    _refuse_support(principal)
    return _state(db, principal, dealership_id)


@router.post(_STAMP, response_model=WorktimeStamped, status_code=201)
def stamp(
    dealership_id: uuid.UUID,
    body: WorktimeStampWrite,
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    """One tap. A second one that finds its «Kommen» or its «Gehen» done answers that one, `written: false`."""

    _refuse_support(principal)
    found = service.stamp(
        db,
        dealership_id=dealership_id,
        user_id=principal.user_id,
        direction=body.direction,
        source=PresenceSource(body.source.value),
        presence_id=body.presence_id,
    )
    db.commit()
    return WorktimeStamped(
        written=found.written,
        presence=WorktimePresenceShort(
            id=found.presence.id, started_at=found.presence.started_at, ended_at=found.presence.ended_at
        ),
        state=_state(db, principal, dealership_id),
    )


@router.post(f"{_STAMP}/notice", response_model=WorktimeStampState)
def close_notice(dealership_id: uuid.UUID, principal: Principal = Depends(_WRITE), db: Session = Depends(get_db)):
    """The person has read what a stamp records; it is not shown again."""

    _refuse_support(principal)
    service.notice_seen(db, dealership_id=dealership_id, user_id=principal.user_id)
    db.commit()
    return _state(db, principal, dealership_id)
