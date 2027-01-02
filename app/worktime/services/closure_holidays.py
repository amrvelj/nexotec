"""The holidays of the people during Betriebsferien (FR-Z-27; KAN-1882): a closure proposes them, a manager
enters them, one approved absence per person.

The closure is platform's and stands by itself; this is worktime's own transaction after it (ADR-047).
It may be repeated: who has the holidays already keeps them, who is named after the closure's days were
moved gets the new days, who is not named keeps what they have. Somebody works through the closure when
they are not named, or when their absence is cancelled afterwards.

- The people are those of the closure's location, and whoever has holidays from it though they have moved
  or left since.
- Who is away then already is left out and shown, never overwritten; so is an absence whose change waits
  for a decision.
- The whole Betrieb is closed by the manager's word, so the manager's own holidays are entered with the
  others and wait for nobody. This is no decision on a request.

A closure that was deleted or is no longer Betriebsferien proposes nothing, but the holidays entered from
it can still be withdrawn. The caller checks that a manager asks, and commits.
"""

import uuid
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.core.errors import NotFoundError, UnprocessableEntityError
from app.core.person_day import Period, periods_overlap
from app.platform.public import CompanyHolidays, get_company_holidays, get_location_labels, list_people
from app.worktime.models.absence import AbsenceOccasion, AbsenceState, WorktimeAbsence
from app.worktime.models.category import WorktimeAbsenceCategory
from app.worktime.models.person import LABEL_LENGTH
from app.worktime.services.absence_facts import LIVE_STATES
from app.worktime.services.absence_periods import PeriodEntry, checked_period, period_of, store_period
from app.worktime.services.absence_rights import Actor
from app.worktime.services.absences import audited, category_on_offer, name_of, open_changes_of, written
from app.worktime.services.away import people_at
from app.worktime.services.categories import list_categories
from app.worktime.services.counting import CountHint, counted_for_people
from app.worktime.services.locks import lock_settings
from app.worktime.services.person_hours import PersonHours, people_hours
from app.worktime.services.starting_set import HOLIDAYS


class ClosureHolidayState(StrEnum):
    NOT_ENTERED = "not_entered"
    ENTERED = "entered"
    # Entered, on other days than the closure's: one of the two was changed.
    DIFFERS = "differs"
    # Another absence takes some of these days.
    ALREADY_AWAY = "already_away"
    # Entered, and the person asks for another period or that it falls away.
    CHANGE_ASKED = "change_asked"
    # Not entered, and the person's hours are unknown on a day.
    NO_PATTERN = "no_pattern"


@dataclass(frozen=True)
class ClosurePerson:
    user_id: uuid.UUID
    user_label: str
    # What the closure takes of the person's holidays; None: not known.
    days: Decimal | None
    state: ClosureHolidayState
    absence: WorktimeAbsence | None


@dataclass(frozen=True)
class ClosureHolidays:
    closure: CompanyHolidays
    location_label: str
    # The active ones that take holiday days, in the Betrieb's order.
    categories: Sequence[WorktimeAbsenceCategory]
    # «Ferien» when it is one of them, else the first; None: there is none.
    proposed: WorktimeAbsenceCategory | None
    people: Sequence[ClosurePerson]


@dataclass(frozen=True)
class Withdrawn:
    count: int
    # Whose absence stays, for a change of it waits for a decision.
    left: Sequence[WorktimeAbsence]


def _not_found() -> NotFoundError:
    return NotFoundError(
        "These company holidays were not found.", details={"reason": "worktime_closure_not_found"}
    )


def _closure_or_404(db: Session, *, dealership_id: uuid.UUID, closure_id: uuid.UUID) -> CompanyHolidays:
    closure = get_company_holidays(db, dealership_id=dealership_id, closure_id=closure_id)
    if closure is None:
        raise _not_found()
    return closure


def _entered_from(
    db: Session, *, dealership_id: uuid.UUID, closure_id: uuid.UUID, lock: bool = False
) -> list[WorktimeAbsence]:
    stmt = (
        select(WorktimeAbsence)
        .where(
            WorktimeAbsence.tenant_id == dealership_id,
            WorktimeAbsence.source_closure_id == closure_id,
            WorktimeAbsence.state == AbsenceState.APPROVED,
        )
        .order_by(WorktimeAbsence.id)
        .execution_options(populate_existing=True)
    )
    return list(db.scalars(stmt.with_for_update() if lock else stmt))


def _away_already(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    period: Period,
    hours: Mapping[uuid.UUID, PersonHours],
    entered: Collection[WorktimeAbsence],
) -> set[uuid.UUID]:
    """Who has another live absence at the same time. A weekly series is in nobody's way
    (`absences.absence_in_the_way`)."""

    others = db.scalars(
        select(WorktimeAbsence).where(
            WorktimeAbsence.tenant_id == dealership_id,
            WorktimeAbsence.user_id.in_(list(hours)),
            WorktimeAbsence.id.not_in([row.id for row in entered]),
            WorktimeAbsence.state.in_(LIVE_STATES),
            WorktimeAbsence.weekdays.is_(None),
            WorktimeAbsence.first_day <= period.last_day,
            WorktimeAbsence.last_day >= period.first_day,
        )
    )
    return {
        other.user_id
        for other in others
        if periods_overlap(period, period_of(other), hours[other.user_id].intervals_on) is not None
    }


def _period_of(closure: CompanyHolidays) -> Period:
    return checked_period(PeriodEntry(closure.first_day, closure.last_day))


def _people_of(
    db: Session, *, dealership_id: uuid.UUID, closure: CompanyHolidays, lock: bool = False
) -> list[ClosurePerson]:
    period = _period_of(closure)
    row_of = {
        row.user_id: row
        for row in _entered_from(db, dealership_id=dealership_id, closure_id=closure.closure_id, lock=lock)
    }
    everybody = list_people(db, dealership_id=dealership_id)
    here = {
        person.user_id
        for person in people_at(db, everybody, dealership_id=dealership_id, location_id=closure.location_id)
    }
    label_of = {
        person.user_id: person.label for person in everybody if person.user_id in here or person.user_id in row_of
    }
    # Who left keeps the holidays they had.
    for row in sorted(row_of.values(), key=lambda row: row.user_label):
        label_of.setdefault(row.user_id, row.user_label)

    hours = people_hours(db, dealership_id=dealership_id, user_ids=list(label_of))
    counted = counted_for_people(
        db,
        dealership_id=dealership_id,
        hours=hours,
        primary_location_of={person.user_id: person.primary_location_id for person in everybody},
        location_id=closure.location_id,
        period=period,
    )
    away = _away_already(db, dealership_id=dealership_id, period=period, hours=hours, entered=row_of.values())
    asked = open_changes_of(db, dealership_id=dealership_id, absence_ids=[row.id for row in row_of.values()])

    def state_of(user_id: uuid.UUID) -> ClosureHolidayState:
        row = row_of.get(user_id)
        if row is not None and row.id in asked:
            return ClosureHolidayState.CHANGE_ASKED
        if row is not None and period_of(row) == period:
            return ClosureHolidayState.ENTERED
        if user_id in away:
            return ClosureHolidayState.ALREADY_AWAY
        if row is not None:
            return ClosureHolidayState.DIFFERS
        if counted[user_id].hint is CountHint.HOURS_UNKNOWN:
            return ClosureHolidayState.NO_PATTERN
        return ClosureHolidayState.NOT_ENTERED

    return [
        ClosurePerson(user_id, label, counted[user_id].days, state_of(user_id), row_of.get(user_id))
        for user_id, label in label_of.items()
    ]


def holidays_of(db: Session, *, dealership_id: uuid.UUID, closure_id: uuid.UUID) -> ClosureHolidays:
    """404 for a closure that is not this Betrieb's or no Betriebsferien. Betriebsferien that became an
    extra free day are read while holidays entered from them still stand, and then list only those people,
    so that the removal of the free day can ask about them (KAN-1918); nobody is entered from a free day
    (`enter_holidays` still refuses it). The caller has called `ensure_starting_set`."""

    closure = get_company_holidays(db, dealership_id=dealership_id, closure_id=closure_id, or_free_day=True)
    if closure is None:
        raise _not_found()
    if not closure.is_company_holidays and not _entered_from(db, dealership_id=dealership_id, closure_id=closure_id):
        raise _not_found()
    people = _people_of(db, dealership_id=dealership_id, closure=closure)
    if not closure.is_company_holidays:
        people = [person for person in people if person.absence is not None]
    categories = [
        category
        for category in list_categories(db, dealership_id=dealership_id, include_inactive=False)
        if category.takes_holiday_days
    ]
    return ClosureHolidays(
        closure=closure,
        location_label=get_location_labels(db, {closure.location_id})[closure.location_id].label,
        categories=categories,
        proposed=next(
            (category for category in categories if category.seed_code == HOLIDAYS), next(iter(categories), None)
        ),
        people=people,
    )


def enter_holidays(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    closure_id: uuid.UUID,
    actor: Actor,
    category_id: uuid.UUID,
    user_ids: Collection[uuid.UUID],
) -> None:
    """Enters the closure's days for the people named, or moves what was entered for them to these days,
    which then keeps its category. All in the caller's one transaction."""

    lock_settings(db, dealership_id)
    closure = _closure_or_404(db, dealership_id=dealership_id, closure_id=closure_id)
    category = category_on_offer(db, dealership_id=dealership_id, category_id=category_id)
    if not category.takes_holiday_days:
        raise UnprocessableEntityError(
            "Company holidays are entered in a category that takes holiday days.",
            details={"reason": "worktime_category_takes_no_holidays"},
        )
    people = {
        person.user_id: person
        for person in _people_of(db, dealership_id=dealership_id, closure=closure, lock=True)
    }
    named = set(user_ids)
    strangers = sorted(str(user_id) for user_id in named - people.keys())
    if strangers:
        raise UnprocessableEntityError(
            "These company holidays do not concern everybody named.",
            details={"reason": "worktime_closure_not_their_location", "userIds": strangers},
        )

    period, now, actor_name = _period_of(closure), utcnow(), name_of(db, actor.user_id)
    for person in (person for user_id, person in people.items() if user_id in named):
        if person.state in (ClosureHolidayState.NOT_ENTERED, ClosureHolidayState.NO_PATTERN):
            row = WorktimeAbsence(
                tenant_id=dealership_id,
                user_id=person.user_id,
                user_label=person.user_label[:LABEL_LENGTH],
                user_label_refreshed_at=now,
                category_id=category.id,
                source_closure_id=closure.closure_id,
                state=AbsenceState.APPROVED,
                entered_by=actor.user_id,
                entered_by_name=actor_name,
                entered_at=now,
                decided_by=actor.user_id,
                decided_by_name=actor_name,
                decided_at=now,
                created_by=actor.user_id,
            )
            store_period(row, period)
            db.add(row)
            written(db, row, category, AbsenceOccasion.ENTERED, actor=actor, actor_name=actor_name, at=now)
        elif person.state is ClosureHolidayState.DIFFERS and person.absence is not None:
            row, before = person.absence, audited(person.absence)
            store_period(row, period)
            row.version += 1
            written(
                db, row, _category_of(db, row), AbsenceOccasion.CHANGED,
                actor=actor, actor_name=actor_name, at=now, before=before,
            )


def withdraw_holidays(
    db: Session, *, dealership_id: uuid.UUID, closure_id: uuid.UUID, actor: Actor
) -> Withdrawn:
    """Cancels what was entered from the closure and still stands, whatever became of the closure."""

    lock_settings(db, dealership_id)
    rows = _entered_from(db, dealership_id=dealership_id, closure_id=closure_id, lock=True)
    if not rows and get_company_holidays(db, dealership_id=dealership_id, closure_id=closure_id) is None:
        raise _not_found()
    asked = open_changes_of(db, dealership_id=dealership_id, absence_ids=[row.id for row in rows])
    left = [row for row in rows if row.id in asked]
    now, actor_name = utcnow(), name_of(db, actor.user_id)
    for row in rows:
        if row.id in asked:
            continue
        before = audited(row)
        row.state = AbsenceState.WITHDRAWN
        row.version += 1
        written(
            db, row, _category_of(db, row), AbsenceOccasion.CANCELLED,
            actor=actor, actor_name=actor_name, at=now, before=before,
        )
    return Withdrawn(len(rows) - len(left), left)


def _category_of(db: Session, row: WorktimeAbsence) -> WorktimeAbsenceCategory:
    return db.get_one(WorktimeAbsenceCategory, row.category_id)
