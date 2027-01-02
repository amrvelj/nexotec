"""A person's days and the times written by hand (FR-Z-04 to FR-Z-06; KAN-1876), and its breaks
(FR-Z-09 to FR-Z-11; KAN-1878).

The person, their superior and a manager open them (`absence_views.may_open`); everybody else, a Nexotec
account and a support session among them, gets 404. The matrix rows `own_time` and `team_time` say whose role
writes at all, `services/presence_rights.py` what of it.
"""

import datetime as dt
import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.concurrency import require_if_match
from app.core.errors import NotFoundError, UnprocessableEntityError
from app.core.idempotent_route import IdempotentRoute
from app.core.permissions import may_write, read_settings_of, refuse_unless_may_write, require_read
from app.core.relative_dates import day_in_session_zone
from app.db import get_db
from app.platform.public import get_primary_location_id, list_people
from app.worktime.api.guard import BASE, refuse_staff_at_work
from app.worktime.models.presence import WorktimePresence, WorktimePresenceCorrection
from app.worktime.schemas.absences import WorktimeAbsenceLabelRead
from app.worktime.schemas.presences import (
    WorktimeBreakMarkRead,
    WorktimeBreakMarkWrite,
    WorktimeDayAbsence,
    WorktimeDayBreak,
    WorktimeDayBreakMay,
    WorktimeDayMay,
    WorktimeDayRead,
    WorktimeDaysTotal,
    WorktimeHours,
    WorktimeNonWorkingRead,
    WorktimePersonDays,
    WorktimePresenceCorrectionRead,
    WorktimePresenceMay,
    WorktimePresenceRead,
    WorktimePresenceWrite,
    WorktimeShortBreak,
)
from app.worktime.services import break_marks, clock
from app.worktime.services import corrections as service
from app.worktime.services.absence_views import label_for, may_open
from app.worktime.services.day_math import DayBreak, DayResult, is_end_missing, total_of
from app.worktime.services.days import PersonRecord, days_between, person_records
from app.worktime.services.platform_refs import name_of_member
from app.worktime.services.presence_rights import PresenceRights, rights_of
from app.worktime.services.viewers import Viewer, viewer_of

router = APIRouter(
    tags=["worktime"], route_class=IdempotentRoute, dependencies=[Depends(refuse_staff_at_work)]
)

_PERSON = f"{BASE}/people/{{user_id}}"
_READ = require_read("own_time")

# Two full months: what a screen shows at once.
MAX_DAYS = 62
_EARLIEST, _LATEST = dt.date(2000, 1, 1), dt.date(2199, 12, 31)


def _row_for(principal: Principal, user_id: uuid.UUID) -> str:
    return "own_time" if user_id == principal.user_id else "team_time"


def _open_person(
    db: Session, principal: Principal, *, dealership_id: uuid.UUID, user_id: uuid.UUID
) -> tuple[Viewer, str]:
    """The reader and the person's name; 404 whether the id names a colleague or nobody."""

    viewer = viewer_of(db, principal, people=list_people(db, dealership_id=dealership_id))
    name = name_of_member(db, dealership_id=dealership_id, user_id=user_id) if may_open(viewer, user_id) else None
    if name is None:
        raise NotFoundError("The person was not found.")
    return viewer, name


def _refuse_far_day(day: dt.date, field: str) -> None:
    if not _EARLIEST <= day <= _LATEST:
        raise UnprocessableEntityError(
            "The day lies too far away.", details={"reason": "worktime_days_range_invalid", "field": field}
        )


def _refuse_unless_writes_for(db: Session, principal: Principal, user_id: uuid.UUID) -> None:
    refuse_unless_may_write(
        _row_for(principal, user_id), principal=principal, settings=read_settings_of(db, principal)
    )


# --- shapes --------------------------------------------------------------------------------


def _correction(row: WorktimePresenceCorrection) -> WorktimePresenceCorrectionRead:
    return WorktimePresenceCorrectionRead(
        old_started_at=row.old_started_at,
        old_ended_at=row.old_ended_at,
        new_started_at=row.new_started_at,
        new_ended_at=row.new_ended_at,
        reason=row.reason,
        by_name=row.corrected_by_name,
        by_the_person=row.by_the_person,
        at=row.corrected_at,
    )


def _presence(
    row: WorktimePresence, record: PersonRecord, rights: PresenceRights | None, *, today: dt.date
) -> WorktimePresenceRead:
    missing = is_end_missing(row.day, row.ended_at, today=today)
    correct = rights is not None and rights.may_change(row.day, today=today)
    complete = rights is not None and missing and rights.may_complete
    return WorktimePresenceRead(
        id=row.id,
        started_at=row.started_at,
        ended_at=row.ended_at,
        start_source=row.start_source,
        end_source=row.end_source,
        end_missing=missing,
        version=row.version,
        corrections=[_correction(entry) for entry in record.corrections_of(row.id)],
        may=WorktimePresenceMay(
            correct=correct,
            correct_needs_reason=correct and rights is not None and rights.change_needs_reason(row.day, today=today),
            complete=complete,
            complete_needs_reason=complete and rights is not None and rights.completion_needs_reason,
        ),
    )


def _break(
    rest: DayBreak, record: PersonRecord, rights: PresenceRights | None, *, day: dt.date, today: dt.date
) -> WorktimeDayBreak:
    said = record.mark_of(day, rest.id)
    return WorktimeDayBreak(
        break_id=rest.id,
        name=rest.name,
        starts_at=rest.starts_at,
        ends_at=rest.ends_at,
        counts_as_working_time=rest.counts_as_working_time,
        minutes=rest.minutes,
        taken=rest.taken,
        mark=WorktimeBreakMarkRead(by_name=said.marked_by_name, at=said.marked_at) if said is not None else None,
        may=WorktimeDayBreakMay(mark=break_marks.may_mark(rest, rights, day=day, today=today)),
    )


def _day(
    record: PersonRecord, result: DayResult, *, viewer: Viewer, rights: PresenceRights | None, now: dt.datetime
) -> WorktimeDayRead:
    """`rights` None: a reader whose role writes nothing."""

    day, today = result.day, day_in_session_zone(now)
    short = record.short_break_on(day, now=now)
    stamps = record.hours.stamps_on(day)
    add = rights is not None and stamps and rights.may_change(day, today=today)
    return WorktimeDayRead(
        day=day,
        target_minutes=result.target_minutes,
        actual_minutes=result.actual_minutes,
        difference_minutes=result.difference_minutes,
        stamps=stamps,
        hours=[WorktimeHours(starts_at=start, ends_at=end) for start, end in record.hours.intervals_on(day)],
        non_working=[
            WorktimeNonWorkingRead(
                kind=entry.kind, part=entry.part, name=entry.name, name_translations=dict(entry.names)
            )
            for entry in record.non_working_on(day)
        ],
        absences=[
            WorktimeDayAbsence(
                label=WorktimeAbsenceLabelRead.model_validate(label_for(viewer, record.user_id, entry.category)),
                part=entry.row.part,
                starts_at=entry.row.starts_at,
                ends_at=entry.row.ends_at,
            )
            for entry in record.absences_on(day)
        ],
        presences=[_presence(row, record, rights, today=today) for row in record.presences_on(day)],
        breaks=[_break(rest, record, rights, day=day, today=today) for rest in record.breaks_on(day, now=now)],
        short_break=(
            WorktimeShortBreak(required_minutes=short.required_minutes, rest_minutes=short.rest_minutes)
            if short is not None
            else None
        ),
        may=WorktimeDayMay(
            add=add,
            add_needs_reason=add and rights is not None and rights.change_needs_reason(day, today=today),
        ),
    )


def _days(
    db: Session,
    principal: Principal,
    viewer: Viewer,
    *,
    dealership_id: uuid.UUID,
    user_id: uuid.UUID,
    first_day: dt.date,
    last_day: dt.date,
) -> tuple[list[WorktimeDayRead], WorktimeDaysTotal]:
    now = clock.now()
    record = person_records(
        db,
        dealership_id=dealership_id,
        primary_location_of={user_id: get_primary_location_id(db, dealership_id=dealership_id, user_id=user_id)},
        first_day=first_day,
        last_day=last_day,
    )[user_id]
    writes = may_write(
        _row_for(principal, user_id), roles=principal.roles, is_dealer_manager=principal.is_dealer_manager
    )
    rights = rights_of(viewer, user_id) if writes else None
    results = [record.result_on(day, now=now) for day in days_between(first_day, last_day)]
    total = total_of(results, today=day_in_session_zone(now))
    return (
        [_day(record, result, viewer=viewer, rights=rights, now=now) for result in results],
        WorktimeDaysTotal(
            target_minutes=total.target_minutes,
            actual_minutes=total.actual_minutes,
            difference_minutes=total.difference_minutes,
            through_day=total.through_day,
        ),
    )


def _written(
    db: Session, principal: Principal, viewer: Viewer, *, dealership_id: uuid.UUID, user_id: uuid.UUID, day: dt.date
) -> WorktimeDayRead:
    """What every write answers: the whole day as it stands now. Commits."""

    db.commit()
    [read], _ = _days(
        db, principal, viewer, dealership_id=dealership_id, user_id=user_id, first_day=day, last_day=day
    )
    return read


# --- routes --------------------------------------------------------------------------------


@router.get(f"{_PERSON}/days", response_model=WorktimePersonDays)
def list_person_days(
    dealership_id: uuid.UUID,
    user_id: uuid.UUID,
    first_day: dt.date = Query(alias="from"),
    last_day: dt.date = Query(alias="to"),
    principal: Principal = Depends(_READ),
    db: Session = Depends(get_db),
):
    """Every day from `from` to `to`, with what was owed and worked; the total ends with yesterday."""

    viewer, name = _open_person(db, principal, dealership_id=dealership_id, user_id=user_id)
    _refuse_far_day(first_day, "from")
    _refuse_far_day(last_day, "to")
    if not 0 <= (last_day - first_day).days < MAX_DAYS:
        raise UnprocessableEntityError(
            f"The days run from one to another at most {MAX_DAYS} days on, both counted.",
            details={"reason": "worktime_days_range_invalid", "field": "to"},
        )
    items, total = _days(
        db, principal, viewer, dealership_id=dealership_id, user_id=user_id, first_day=first_day, last_day=last_day
    )
    return WorktimePersonDays(user_id=user_id, user_label=name, items=items, total=total)


@router.post(f"{_PERSON}/presences", response_model=WorktimeDayRead, status_code=201)
def add_presence(
    dealership_id: uuid.UUID,
    user_id: uuid.UUID,
    body: WorktimePresenceWrite,
    principal: Principal = Depends(_READ),
    db: Session = Depends(get_db),
):
    """A presence nobody stamped; without an end only for today. Answers its day."""

    viewer, _ = _open_person(db, principal, dealership_id=dealership_id, user_id=user_id)
    _refuse_unless_writes_for(db, principal, user_id)
    presence = service.add(
        db,
        dealership_id=dealership_id,
        user_id=user_id,
        actor=viewer,
        started_at=body.started_at,
        ended_at=body.ended_at,
        reason=body.reason,
    )
    return _written(db, principal, viewer, dealership_id=dealership_id, user_id=user_id, day=presence.day)


@router.post(f"{BASE}/presences/{{presence_id}}/corrections", response_model=WorktimeDayRead)
def correct_presence(
    dealership_id: uuid.UUID,
    presence_id: uuid.UUID,
    body: WorktimePresenceWrite,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_READ),
    db: Session = Depends(get_db),
):
    """Other times for a presence, or the end that is missing; the old ones are kept. Answers its day."""

    user_id = service.person_of_presence(db, dealership_id=dealership_id, presence_id=presence_id)
    viewer = viewer_of(db, principal, people=list_people(db, dealership_id=dealership_id))
    if user_id is None or not may_open(viewer, user_id):
        raise NotFoundError("The presence was not found.")
    _refuse_unless_writes_for(db, principal, user_id)
    presence = service.correct(
        db,
        dealership_id=dealership_id,
        user_id=user_id,
        presence_id=presence_id,
        expected_version=if_match,
        actor=viewer,
        started_at=body.started_at,
        ended_at=body.ended_at,
        reason=body.reason,
    )
    return _written(db, principal, viewer, dealership_id=dealership_id, user_id=user_id, day=presence.day)


@router.put(f"{_PERSON}/days/{{day}}/breaks/{{break_id}}", response_model=WorktimeDayRead)
def mark_break(
    dealership_id: uuid.UUID,
    user_id: uuid.UUID,
    day: dt.date,
    break_id: uuid.UUID,
    body: WorktimeBreakMarkWrite,
    principal: Principal = Depends(_READ),
    db: Session = Depends(get_db),
):
    """«Pause nicht gemacht», or that taken back. The last word holds and every one is kept, so there is no
    version to match. Answers the day."""

    viewer, _ = _open_person(db, principal, dealership_id=dealership_id, user_id=user_id)
    _refuse_unless_writes_for(db, principal, user_id)
    _refuse_far_day(day, "day")
    break_marks.mark(
        db,
        dealership_id=dealership_id,
        user_id=user_id,
        day=day,
        break_id=break_id,
        taken=body.taken,
        actor=viewer,
    )
    return _written(db, principal, viewer, dealership_id=dealership_id, user_id=user_id, day=day)
