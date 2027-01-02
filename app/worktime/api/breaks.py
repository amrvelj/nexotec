"""The fixed breaks in Dealer Administration (Verwaltung › Betrieb › Arbeitszeit, KAN-1872).

Part of every Betrieb, so behind no module gate. The matrix row `worktime_settings`: the manager
reads and writes. The session guard counts this router as Dealer Administration, so the breaks are
set up before activation, by staff too.
"""

import uuid

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.concurrency import require_if_match
from app.core.idempotent_route import IdempotentRoute
from app.core.permissions import require_read, require_write
from app.db import get_db
from app.worktime.api.guard import BASE, guard
from app.worktime.models.fixed_break import WorktimeBreak
from app.worktime.schemas.breaks import WorktimeBreakList, WorktimeBreakRead, WorktimeBreakWrite
from app.worktime.services import breaks as service

router = APIRouter(tags=["worktime"], route_class=IdempotentRoute)

_READ = require_read("worktime_settings")
_WRITE = require_write("worktime_settings")


def _read(row: WorktimeBreak) -> WorktimeBreakRead:
    return WorktimeBreakRead(
        id=row.id,
        name=row.name,
        starts_at=row.starts_at,
        ends_at=row.ends_at,
        minutes=service.minutes_of_break(row),
        weekdays=service.weekdays_of(row.weekdays),
        location_id=row.location_id,
        location_label=row.location_label,
        counts_as_working_time=row.counts_as_working_time,
        version=row.version,
    )


def _entry(body: WorktimeBreakWrite) -> service.BreakEntry:
    return service.BreakEntry(**body.model_dump())


@router.get(f"{BASE}/breaks", response_model=WorktimeBreakList)
def list_breaks(dealership_id: uuid.UUID, principal: Principal = Depends(_READ), db: Session = Depends(get_db)):
    guard(db, dealership_id, principal)
    return WorktimeBreakList(items=[_read(row) for row in service.list_breaks(db, dealership_id=dealership_id)])


@router.post(f"{BASE}/breaks", response_model=WorktimeBreakRead, status_code=201)
def create_break(
    dealership_id: uuid.UUID,
    body: WorktimeBreakWrite,
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    guard(db, dealership_id, principal)
    row = service.create_break(db, dealership_id=dealership_id, actor_id=principal.user_id, entry=_entry(body))
    db.commit()
    return _read(row)


@router.put(f"{BASE}/breaks/{{break_id}}", response_model=WorktimeBreakRead)
def update_break(
    dealership_id: uuid.UUID,
    break_id: uuid.UUID,
    body: WorktimeBreakWrite,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    guard(db, dealership_id, principal)
    row = service.change_break(
        db,
        dealership_id=dealership_id,
        break_id=break_id,
        expected_version=if_match,
        actor_id=principal.user_id,
        entry=_entry(body),
    )
    db.commit()
    return _read(row)


@router.delete(f"{BASE}/breaks/{{break_id}}", status_code=204)
def delete_break(
    dealership_id: uuid.UUID,
    break_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    guard(db, dealership_id, principal)
    service.delete_break(
        db, dealership_id=dealership_id, break_id=break_id, expected_version=if_match, actor_id=principal.user_id
    )
    db.commit()
    return Response(status_code=204)
