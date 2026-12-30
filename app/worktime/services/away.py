"""Who is away on which day, for everybody in the Betrieb (PRD «Who may do what»; Z-D-11; KAN-1873).

A colleague learns that somebody is away and when, and the category only as `absence_views.label_for`
allows. An absence is named by no id and carries no note, no reason and no history.
"""

import datetime as dt
import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.person_day import DayPart, Period, days_of
from app.core.text_fold import fold_name
from app.platform.public import PersonFacts, get_only_active_location_id
from app.worktime.models.absence import AbsenceState, WorktimeAbsence
from app.worktime.models.category import WorktimeAbsenceCategory
from app.worktime.services.absence_facts import LIVE_STATES
from app.worktime.services.absence_periods import period_of
from app.worktime.services.absence_views import AbsenceLabel, label_for, may_know_of
from app.worktime.services.viewers import Viewer


@dataclass(frozen=True)
class AwayDay:
    day: dt.date
    part: DayPart
    starts_at: dt.time | None
    ends_at: dt.time | None
    state: AbsenceState
    label: AbsenceLabel


@dataclass(frozen=True)
class AwayPerson:
    person: PersonFacts
    days: Sequence[AwayDay]


@dataclass(frozen=True)
class AwayColleague:
    user_label: str
    label: AbsenceLabel


def people_at(
    db: Session, people: Sequence[PersonFacts], *, dealership_id: uuid.UUID, location_id: uuid.UUID
) -> list[PersonFacts]:
    """Those of the location: by their primary one; who has none belongs to the Betrieb's only one."""

    only = get_only_active_location_id(db, dealership_id=dealership_id)
    return [person for person in people if (person.primary_location_id or only) == location_id]


def who_is_away(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    viewer: Viewer,
    people: Sequence[PersonFacts],
    first_day: dt.date,
    last_day: dt.date,
) -> list[AwayPerson]:
    """Those of `people`, in their order, who are away on some of these days. A series gives way to an
    approved single absence on its day."""

    found = db.execute(
        select(WorktimeAbsence, WorktimeAbsenceCategory)
        .join(WorktimeAbsenceCategory, WorktimeAbsenceCategory.id == WorktimeAbsence.category_id)
        .where(
            WorktimeAbsence.tenant_id == dealership_id,
            WorktimeAbsence.user_id.in_([person.user_id for person in people]),
            WorktimeAbsence.state.in_(LIVE_STATES),
            WorktimeAbsence.first_day <= last_day,
            WorktimeAbsence.last_day >= first_day,
        )
        .order_by(WorktimeAbsence.first_day, WorktimeAbsence.starts_at.nulls_first(), WorktimeAbsence.id)
    ).all()
    singles: dict[uuid.UUID, list[Period]] = defaultdict(list)
    for row, _ in found:
        if row.weekdays is None and row.state is AbsenceState.APPROVED:
            singles[row.user_id].append(period_of(row))

    days: dict[uuid.UUID, list[AwayDay]] = defaultdict(list)
    for row, category in found:
        if not may_know_of(viewer, row):
            continue
        label = label_for(viewer, row.user_id, category)
        for day in days_of(period_of(row), first_day, last_day):
            if row.weekdays is not None and any(single.covers(day) for single in singles[row.user_id]):
                continue
            days[row.user_id].append(AwayDay(day, row.part, row.starts_at, row.ends_at, row.state, label))
    return [
        AwayPerson(person, sorted(days[person.user_id], key=lambda entry: entry.day))
        for person in people
        if days.get(person.user_id)
    ]


def colleagues_away(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    viewer: Viewer,
    people: Sequence[PersonFacts],
    person: PersonFacts,
    period: Period,
) -> list[AwayColleague]:
    """Who of the person's department is away already on a day of `period`: approved absences only, each
    colleague once per category. Without a department: nobody can be named."""

    department = fold_name(person.department or "")
    if not department:
        return []
    peers = [
        other
        for other in people
        if other.user_id != person.user_id and fold_name(other.department or "") == department
    ]
    found: list[AwayColleague] = []
    for away in who_is_away(
        db,
        dealership_id=dealership_id,
        viewer=viewer,
        people=peers,
        first_day=period.first_day,
        last_day=period.last_day,
    ):
        for entry in away.days:
            colleague = AwayColleague(away.person.label, entry.label)
            if entry.state is AbsenceState.APPROVED and period.covers(entry.day) and colleague not in found:
                found.append(colleague)
    return found
