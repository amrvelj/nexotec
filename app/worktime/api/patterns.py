"""A person's working patterns in Dealer Administration (Verwaltung › Benutzer, tab
«Arbeitszeit», KAN-1872). Behind no module gate and open before activation, as the breaks.

The matrix row `working_patterns`: the manager reads and writes. The person and the person's
superior read too, which no role says, so the read is checked here. If-Match is the version of the
person, one for all of the patterns; 0 before the first.
"""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.auth import Principal, get_current_principal
from app.core.concurrency import require_if_match
from app.core.errors import ForbiddenError
from app.core.idempotent_route import IdempotentRoute
from app.core.permissions import may_read, require_write
from app.db import get_db
from app.platform.public import get_line_manager_id
from app.worktime.api.guard import BASE, guard
from app.worktime.schemas.patterns import (
    WorktimePatternDayRead,
    WorktimePatternRead,
    WorktimePatternWrite,
    WorktimePersonPatternsRead,
)
from app.worktime.schemas.weeks import hours_of
from app.worktime.services import patterns as service
from app.worktime.services.weeks import monday_of

router = APIRouter(tags=["worktime"], route_class=IdempotentRoute)

_PATTERNS = f"{BASE}/people/{{user_id}}/patterns"
_WRITE = require_write("working_patterns")


def _refuse_unless_reader(db: Session, principal: Principal, *, dealership_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """The manager, the person, the person's superior; 403 for anybody else, whether the id names
    a colleague or nobody."""

    if may_read("working_patterns", roles=principal.roles, is_dealer_manager=principal.is_dealer_manager):
        return
    if principal.user_id in (user_id, get_line_manager_id(db, dealership_id=dealership_id, user_id=user_id)):
        return
    raise ForbiddenError("Not permitted to read this person's working hours.")


def _pattern(view: service.PatternView) -> WorktimePatternRead:
    return WorktimePatternRead(
        id=view.row.id,
        valid_from=view.row.valid_from,
        valid_to=view.valid_to,
        stamps=view.row.stamps,
        two_weeks=view.row.two_weeks,
        week_one_starts_on=monday_of(view.row.valid_from),
        template_name=view.row.template_name,
        template_adapted=view.row.template_adapted,
        days=[
            WorktimePatternDayRead(
                week=day.week,
                weekday=day.weekday,
                starts_at=day.starts_at,
                ends_at=day.ends_at,
                second_starts_at=day.second_starts_at,
                second_ends_at=day.second_ends_at,
                target_minutes=minutes,
            )
            for day, minutes in zip(view.days, view.target.day_minutes, strict=True)
        ],
        week_minutes=view.target.week_minutes,
        percent=view.target.percent,
        breaks_taken_off=view.target.breaks_taken_off,
        may_change=view.may_change,
    )


def _read(db: Session, dealership_id: uuid.UUID, user_id: uuid.UUID) -> WorktimePersonPatternsRead:
    found = service.person_patterns(db, dealership_id=dealership_id, user_id=user_id)
    return WorktimePersonPatternsRead(
        user_id=found.user_id,
        user_label=found.user_label,
        version=found.version,
        full_week_minutes=found.full_week_minutes,
        current=_pattern(found.current) if found.current is not None else None,
        upcoming=[_pattern(view) for view in found.upcoming],
        earlier=[_pattern(view) for view in found.earlier],
    )


def _entry(body: WorktimePatternWrite) -> service.PatternEntry:
    return service.PatternEntry(
        valid_from=body.valid_from,
        stamps=body.stamps,
        two_weeks=body.two_weeks,
        template_id=body.template_id,
        days=hours_of(body.days),
    )


@router.get(_PATTERNS, response_model=WorktimePersonPatternsRead)
def read_patterns(
    dealership_id: uuid.UUID,
    user_id: uuid.UUID,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    guard(db, dealership_id, principal)
    _refuse_unless_reader(db, principal, dealership_id=dealership_id, user_id=user_id)
    return _read(db, dealership_id, user_id)


@router.post(_PATTERNS, response_model=WorktimePersonPatternsRead, status_code=201)
def add_pattern(
    dealership_id: uuid.UUID,
    user_id: uuid.UUID,
    body: WorktimePatternWrite,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    guard(db, dealership_id, principal)
    service.add_pattern(
        db,
        dealership_id=dealership_id,
        user_id=user_id,
        expected_version=if_match,
        actor_id=principal.user_id,
        entry=_entry(body),
    )
    db.commit()
    return _read(db, dealership_id, user_id)


@router.put(f"{_PATTERNS}/{{pattern_id}}", response_model=WorktimePersonPatternsRead)
def change_pattern(
    dealership_id: uuid.UUID,
    user_id: uuid.UUID,
    pattern_id: uuid.UUID,
    body: WorktimePatternWrite,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    guard(db, dealership_id, principal)
    service.change_pattern(
        db,
        dealership_id=dealership_id,
        user_id=user_id,
        pattern_id=pattern_id,
        expected_version=if_match,
        actor_id=principal.user_id,
        entry=_entry(body),
    )
    db.commit()
    return _read(db, dealership_id, user_id)


@router.delete(f"{_PATTERNS}/{{pattern_id}}", response_model=WorktimePersonPatternsRead)
def remove_pattern(
    dealership_id: uuid.UUID,
    user_id: uuid.UUID,
    pattern_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE),
    db: Session = Depends(get_db),
):
    """Answers the patterns that are left, with the person's new version."""

    guard(db, dealership_id, principal)
    service.remove_pattern(
        db,
        dealership_id=dealership_id,
        user_id=user_id,
        pattern_id=pattern_id,
        expected_version=if_match,
        actor_id=principal.user_id,
    )
    db.commit()
    return _read(db, dealership_id, user_id)
