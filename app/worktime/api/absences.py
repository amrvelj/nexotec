"""A person's absences (FR-Z-15, FR-Z-16, FR-Z-19; KAN-1873): request, enter, change, decide.

People's data: a Nexotec account gets 404 (`refuse_staff_at_work`, and `absence_views.may_open` inside a
support session), and nothing passes before the Betrieb is activated. The matrix rows `own_time` and
`team_time` say whose role writes at all. Whose absence it is, is judged here and in
`services/absences.py`: the person, the superior and a manager open it, everybody else gets 404.
"""

import datetime as dt
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.concurrency import require_if_match
from app.core.errors import ForbiddenError, NotFoundError
from app.core.idempotent_route import IdempotentRoute
from app.core.permissions import may_write, read_settings_of, refuse_unless_may_write, require_read, require_write
from app.core.person_day import DayPart, Period
from app.db import get_db
from app.platform.public import PersonFacts, list_people
from app.worktime.api.guard import BASE, refuse_staff_at_work
from app.worktime.models.absence import MAX_SPAN_DAYS, WorktimeAbsence
from app.worktime.schemas.absences import (
    WorktimeAbsenceChangeRequest,
    WorktimeAbsenceChoice,
    WorktimeAbsenceChoiceList,
    WorktimeAbsenceHistoryDetails,
    WorktimeAbsenceHistoryRead,
    WorktimeAbsenceInTheWay,
    WorktimeAbsenceKind,
    WorktimeAbsenceLabelRead,
    WorktimeAbsenceList,
    WorktimeAbsenceMay,
    WorktimeAbsenceOpenChange,
    WorktimeAbsencePeriodRead,
    WorktimeAbsencePeriodWrite,
    WorktimeAbsencePreview,
    WorktimeAbsenceRead,
    WorktimeAbsenceRefusal,
    WorktimeAbsenceWrite,
    WorktimeAwayColleague,
    WorktimeLedPeople,
    WorktimeLedPerson,
    WorktimeSkippedDay,
)
from app.worktime.services import absences as service
from app.worktime.services.absence_periods import PeriodEntry, stated_period
from app.worktime.services.absence_preview import preview_of
from app.worktime.services.absence_reads import AbsenceView, absence_of, absence_views, person_absences
from app.worktime.services.absence_rights import Actor, standing_of
from app.worktime.services.absence_views import may_open
from app.worktime.services.categories import list_categories
from app.worktime.services.platform_refs import name_of_member
from app.worktime.services.starting_set import SICKNESS, ensure_starting_set
from app.worktime.services.viewers import Viewer, viewer_of

router = APIRouter(
    tags=["worktime"], route_class=IdempotentRoute, dependencies=[Depends(refuse_staff_at_work)]
)

_PERSON = f"{BASE}/people/{{user_id}}"
_ABSENCE = f"{BASE}/absences/{{absence_id}}"
_CHANGE = f"{_ABSENCE}/change-request"
_READ = require_read("own_time")
# What only the person does with their own; what only who leads them does. What either does reads first and
# asks the row once it knows whose absence it is (`_refuse_unless_writes_for`).
_WRITE_OWN = require_write("own_time")
_WRITE_TEAM = require_write("team_time")

# One list answers at most what an absence reaches back and ahead by default.
_BACK, _AHEAD = dt.timedelta(days=365), dt.timedelta(days=MAX_SPAN_DAYS)


# --- who asks ------------------------------------------------------------------------------


def _reader(db: Session, principal: Principal) -> tuple[Viewer, list[PersonFacts]]:
    people = list_people(db, dealership_id=principal.tenant_id)
    return viewer_of(db, principal, people=people), people


def _actor(principal: Principal) -> Actor:
    return Actor(user_id=principal.user_id, is_manager=principal.is_dealer_manager)


def _row_for(principal: Principal, user_id: uuid.UUID) -> str:
    return "own_time" if user_id == principal.user_id else "team_time"


def _refuse_unless_writes_for(db: Session, principal: Principal, user_id: uuid.UUID) -> None:
    """403 unless their role writes this person's absences: their own, or somebody else's."""

    refuse_unless_may_write(
        _row_for(principal, user_id), principal=principal, settings=read_settings_of(db, principal)
    )


def _open_person(
    db: Session, principal: Principal, *, dealership_id: uuid.UUID, user_id: uuid.UUID
) -> tuple[Viewer, list[PersonFacts]]:
    """404 unless the reader may open this person's absences, whether the id names a colleague or nobody."""

    viewer, people = _reader(db, principal)
    if not may_open(viewer, user_id) or name_of_member(db, dealership_id=dealership_id, user_id=user_id) is None:
        raise NotFoundError("The person was not found.")
    return viewer, people


def _open_absence(
    db: Session, principal: Principal, *, dealership_id: uuid.UUID, absence_id: uuid.UUID
) -> WorktimeAbsence:
    row = absence_of(db, dealership_id=dealership_id, absence_id=absence_id)
    if row is None or not may_open(_reader(db, principal)[0], row.user_id):
        raise NotFoundError("The absence was not found.")
    return row


# --- shapes --------------------------------------------------------------------------------


def _period(period: Period) -> WorktimeAbsencePeriodRead:
    return WorktimeAbsencePeriodRead.model_validate(stated_period(period))


def _entry(body: WorktimeAbsencePeriodWrite) -> PeriodEntry:
    return PeriodEntry(
        first_day=body.first_day,
        last_day=body.last_day,
        weekdays=body.weekdays,
        excluded_days=body.excluded_days,
        part=body.part,
        starts_at=body.starts_at,
        ends_at=body.ends_at,
    )


def _absence_entry(body: WorktimeAbsenceWrite) -> service.AbsenceEntry:
    return service.AbsenceEntry(category_id=body.category_id, period=_entry(body), note=body.note)


def _shape(view: AbsenceView) -> WorktimeAbsenceRead:
    row, category, change = view.row, view.category, view.open_change
    return WorktimeAbsenceRead(
        **_period(service.period_of(row)).model_dump(),
        id=row.id,
        user_id=row.user_id,
        user_label=row.user_label,
        category=WorktimeAbsenceKind(
            id=category.id,
            name=category.name,
            name_translations=category.name_translations or {},
            colour=category.colour,
            is_active=category.is_active,
        ),
        state=row.state,
        days=view.counted.days,
        hint=view.counted.hint,
        note=row.note,
        entered_by_name=row.entered_by_name,
        entered_at=row.entered_at,
        decided_by_name=row.decided_by_name,
        decided_at=row.decided_at,
        refusal_reason=row.refusal_reason,
        open_change=(
            WorktimeAbsenceOpenChange(
                period=_period(change.period) if change.period is not None else None,
                days=change.counted.days if change.counted is not None else None,
                asked_by_name=change.row.asked_by_name,
                asked_at=change.row.asked_at,
            )
            if change is not None
            else None
        ),
        history=[
            WorktimeAbsenceHistoryRead(
                occasion=entry.occasion,
                happened_at=entry.happened_at,
                actor_name=entry.actor_name,
                details=WorktimeAbsenceHistoryDetails.model_validate(entry.details),
            )
            for entry in view.history
        ],
        may=WorktimeAbsenceMay.model_validate(view.may),
        version=row.version,
    )


def _read(
    db: Session, principal: Principal, *, dealership_id: uuid.UUID, user_id: uuid.UUID, rows: list[WorktimeAbsence]
) -> list[WorktimeAbsenceRead]:
    writes = may_write(_row_for(principal, user_id), roles=principal.roles, is_dealer_manager=principal.is_dealer_manager)
    views = absence_views(
        db,
        dealership_id=dealership_id,
        user_id=user_id,
        rows=rows,
        actor=_actor(principal) if writes else None,
        today=service.today(),
    )
    return [_shape(view) for view in views]


def _written(db: Session, principal: Principal, row: WorktimeAbsence) -> WorktimeAbsenceRead:
    """What every write answers: the absence as it stands now. Commits."""

    db.commit()
    [read] = _read(db, principal, dealership_id=row.tenant_id, user_id=row.user_id, rows=[row])
    return read


# --- what there is to choose ---------------------------------------------------------------


@router.get(f"{BASE}/absence-choices", response_model=WorktimeAbsenceChoiceList)
def list_absence_choices(
    dealership_id: uuid.UUID, principal: Principal = Depends(_READ), db: Session = Depends(get_db)
):
    """The kinds an absence can be, the active ones in the Betrieb's order. The first read copies Nexotec's
    starting set."""

    if ensure_starting_set(db, dealership_id=dealership_id):
        db.commit()
    return WorktimeAbsenceChoiceList(
        items=[
            WorktimeAbsenceChoice(
                id=row.id,
                name=row.name,
                name_translations=row.name_translations or {},
                colour=row.colour,
                needs_approval=row.needs_approval,
                takes_holiday_days=row.takes_holiday_days,
                is_sickness=row.seed_code == SICKNESS,
            )
            for row in list_categories(db, dealership_id=dealership_id, include_inactive=False)
        ]
    )


@router.get(f"{BASE}/people-i-lead", response_model=WorktimeLedPeople)
def list_people_i_lead(dealership_id: uuid.UUID, principal: Principal = Depends(_READ), db: Session = Depends(get_db)):
    """For whom the reader enters absences: a superior's people, everybody but themselves for a manager."""

    viewer, people = _reader(db, principal)
    led = [person for person in people if person.user_id != viewer.user_id and may_open(viewer, person.user_id)]
    return WorktimeLedPeople(
        items=[WorktimeLedPerson(user_id=person.user_id, user_label=person.label) for person in led],
        all=viewer.is_manager,
    )


# --- a person's absences -------------------------------------------------------------------


@router.get(f"{_PERSON}/absences", response_model=WorktimeAbsenceList)
def list_person_absences(
    dealership_id: uuid.UUID,
    user_id: uuid.UUID,
    first_day: dt.date | None = Query(default=None, alias="from"),
    last_day: dt.date | None = Query(default=None, alias="to"),
    principal: Principal = Depends(_READ),
    db: Session = Depends(get_db),
):
    """Those that touch the days from `from` to `to`, in every state, the latest first; without them, from
    a year back to two years ahead."""

    _open_person(db, principal, dealership_id=dealership_id, user_id=user_id)
    today = service.today()
    rows = person_absences(
        db,
        dealership_id=dealership_id,
        user_id=user_id,
        first_day=first_day or today - _BACK,
        last_day=last_day or today + _AHEAD,
    )
    return WorktimeAbsenceList(items=_read(db, principal, dealership_id=dealership_id, user_id=user_id, rows=rows))


@router.get(f"{_PERSON}/absence-preview", response_model=WorktimeAbsencePreview)
def preview_absence(
    dealership_id: uuid.UUID,
    user_id: uuid.UUID,
    category_id: uuid.UUID = Query(alias="categoryId"),
    first_day: dt.date = Query(alias="firstDay"),
    last_day: dt.date = Query(alias="lastDay"),
    part: DayPart = DayPart.WHOLE,
    starts_at: dt.time | None = Query(default=None, alias="startsAt"),
    ends_at: dt.time | None = Query(default=None, alias="endsAt"),
    weekdays: Annotated[list[int] | None, Query(max_length=7)] = None,
    excluded_days: Annotated[list[dt.date] | None, Query(alias="excludedDays", max_length=MAX_SPAN_DAYS)] = None,
    absence_id: uuid.UUID | None = Query(default=None, alias="absenceId"),
    principal: Principal = Depends(_READ),
    db: Session = Depends(get_db),
):
    """What this absence would be, before it is sent; `absenceId`: of an absence that is to be changed.
    Asked only by who may enter it. Writes nothing."""

    viewer, people = _open_person(db, principal, dealership_id=dealership_id, user_id=user_id)
    _refuse_unless_writes_for(db, principal, user_id)
    standing = standing_of(db, dealership_id=dealership_id, actor=_actor(principal), user_id=user_id)
    if standing is None:
        raise ForbiddenError(
            "Absences are entered by the person, their superior or a manager.",
            details={"reason": "worktime_absence_not_your_team"},
        )
    absence = None
    if absence_id is not None:
        absence = absence_of(db, dealership_id=dealership_id, absence_id=absence_id)
        if absence is None or absence.user_id != user_id:
            raise NotFoundError("The absence was not found.")
    found = preview_of(
        db,
        dealership_id=dealership_id,
        viewer=viewer,
        standing=standing,
        people=people,
        user_id=user_id,
        category_id=category_id,
        entry=PeriodEntry(
            first_day=first_day,
            last_day=last_day,
            weekdays=weekdays,
            excluded_days=excluded_days or (),
            part=part,
            starts_at=starts_at,
            ends_at=ends_at,
        ),
        absence=absence,
    )
    return WorktimeAbsencePreview(
        days=found.counted.days,
        hint=found.counted.hint,
        takes_holiday_days=found.takes_holiday_days,
        skipped=[
            WorktimeSkippedDay(
                day=skipped.day,
                part=skipped.part,
                cause=skipped.cause,
                name=skipped.name,
                name_translations=dict(skipped.names),
            )
            for skipped in found.counted.skipped
        ],
        department=found.department,
        away_colleagues=[
            WorktimeAwayColleague(user_label=away.user_label, label=WorktimeAbsenceLabelRead.model_validate(away.label))
            for away in found.away
        ],
        resulting_state=found.state,
        goes_to=list(found.goes_to),
        overlaps=(
            WorktimeAbsenceInTheWay(first_day=found.in_the_way.first_day, last_day=found.in_the_way.last_day)
            if found.in_the_way is not None
            else None
        ),
    )


@router.post(f"{_PERSON}/absences", response_model=WorktimeAbsenceRead, status_code=201)
def enter_absence(
    dealership_id: uuid.UUID,
    user_id: uuid.UUID,
    body: WorktimeAbsenceWrite,
    principal: Principal = Depends(_READ),
    db: Session = Depends(get_db),
):
    """«Absenz beantragen» by the person, «Absenz erfassen» by the superior or a manager."""

    _open_person(db, principal, dealership_id=dealership_id, user_id=user_id)
    _refuse_unless_writes_for(db, principal, user_id)
    row = service.enter(
        db, dealership_id=dealership_id, actor=_actor(principal), user_id=user_id, entry=_absence_entry(body)
    )
    return _written(db, principal, row)


# --- one absence ---------------------------------------------------------------------------


@router.get(_ABSENCE, response_model=WorktimeAbsenceRead)
def read_absence(
    dealership_id: uuid.UUID,
    absence_id: uuid.UUID,
    principal: Principal = Depends(_READ),
    db: Session = Depends(get_db),
):
    row = _open_absence(db, principal, dealership_id=dealership_id, absence_id=absence_id)
    [read] = _read(db, principal, dealership_id=dealership_id, user_id=row.user_id, rows=[row])
    return read


@router.put(_ABSENCE, response_model=WorktimeAbsenceRead)
def change_absence(
    dealership_id: uuid.UUID,
    absence_id: uuid.UUID,
    body: WorktimeAbsenceWrite,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_READ),
    db: Session = Depends(get_db),
):
    opened = _open_absence(db, principal, dealership_id=dealership_id, absence_id=absence_id)
    _refuse_unless_writes_for(db, principal, opened.user_id)
    row = service.change(
        db,
        dealership_id=dealership_id,
        actor=_actor(principal),
        absence_id=absence_id,
        expected_version=if_match,
        entry=_absence_entry(body),
    )
    return _written(db, principal, row)


@router.post(f"{_ABSENCE}/withdrawal", response_model=WorktimeAbsenceRead)
def withdraw_absence(
    dealership_id: uuid.UUID,
    absence_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_READ),
    db: Session = Depends(get_db),
):
    """The person takes a request back; an approved absence is cancelled."""

    opened = _open_absence(db, principal, dealership_id=dealership_id, absence_id=absence_id)
    _refuse_unless_writes_for(db, principal, opened.user_id)
    row = service.withdraw(
        db,
        dealership_id=dealership_id,
        actor=_actor(principal),
        absence_id=absence_id,
        expected_version=if_match,
    )
    return _written(db, principal, row)


@router.post(f"{_ABSENCE}/approval", response_model=WorktimeAbsenceRead)
def approve_absence(
    dealership_id: uuid.UUID,
    absence_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE_TEAM),
    db: Session = Depends(get_db),
):
    _open_absence(db, principal, dealership_id=dealership_id, absence_id=absence_id)
    row = service.approve(
        db,
        dealership_id=dealership_id,
        actor=_actor(principal),
        absence_id=absence_id,
        expected_version=if_match,
    )
    return _written(db, principal, row)


@router.post(f"{_ABSENCE}/refusal", response_model=WorktimeAbsenceRead)
def refuse_absence(
    dealership_id: uuid.UUID,
    absence_id: uuid.UUID,
    body: WorktimeAbsenceRefusal,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE_TEAM),
    db: Session = Depends(get_db),
):
    _open_absence(db, principal, dealership_id=dealership_id, absence_id=absence_id)
    row = service.refuse(
        db,
        dealership_id=dealership_id,
        actor=_actor(principal),
        absence_id=absence_id,
        expected_version=if_match,
        refusal_reason=body.reason,
    )
    return _written(db, principal, row)


# --- the change of an approved absence -----------------------------------------------------


@router.post(_CHANGE, response_model=WorktimeAbsenceRead)
def ask_change(
    dealership_id: uuid.UUID,
    absence_id: uuid.UUID,
    body: WorktimeAbsenceChangeRequest,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE_OWN),
    db: Session = Depends(get_db),
):
    """The person asks for another period, or that the absence falls away. It stands until that is decided."""

    _open_absence(db, principal, dealership_id=dealership_id, absence_id=absence_id)
    row = service.ask_change(
        db,
        dealership_id=dealership_id,
        actor=_actor(principal),
        absence_id=absence_id,
        expected_version=if_match,
        entry=_entry(body.period) if body.period is not None else None,
    )
    return _written(db, principal, row)


@router.post(f"{_CHANGE}/withdrawal", response_model=WorktimeAbsenceRead)
def withdraw_change(
    dealership_id: uuid.UUID,
    absence_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE_OWN),
    db: Session = Depends(get_db),
):
    _open_absence(db, principal, dealership_id=dealership_id, absence_id=absence_id)
    row = service.withdraw_change(
        db,
        dealership_id=dealership_id,
        actor=_actor(principal),
        absence_id=absence_id,
        expected_version=if_match,
    )
    return _written(db, principal, row)


@router.post(f"{_CHANGE}/approval", response_model=WorktimeAbsenceRead)
def approve_change(
    dealership_id: uuid.UUID,
    absence_id: uuid.UUID,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE_TEAM),
    db: Session = Depends(get_db),
):
    _open_absence(db, principal, dealership_id=dealership_id, absence_id=absence_id)
    row = service.decide_change(
        db,
        dealership_id=dealership_id,
        actor=_actor(principal),
        absence_id=absence_id,
        expected_version=if_match,
        approve=True,
    )
    return _written(db, principal, row)


@router.post(f"{_CHANGE}/refusal", response_model=WorktimeAbsenceRead)
def refuse_change(
    dealership_id: uuid.UUID,
    absence_id: uuid.UUID,
    body: WorktimeAbsenceRefusal,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(_WRITE_TEAM),
    db: Session = Depends(get_db),
):
    _open_absence(db, principal, dealership_id=dealership_id, absence_id=absence_id)
    row = service.decide_change(
        db,
        dealership_id=dealership_id,
        actor=_actor(principal),
        absence_id=absence_id,
        expected_version=if_match,
        approve=False,
        refusal_reason=body.reason,
    )
    return _written(db, principal, row)
