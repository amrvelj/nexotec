"""The days of people, loaded for `day_math.py` (FR-Z-04; KAN-1876): patterns, breaks, holidays, absences,
presences, their corrections and the breaks not taken, with the same number of queries for any number of people and days.

The breaks are those that held on each day (`break_calendar.py`) at the person's primary location as it is
now, the holidays those of it or of the Betrieb's only one, as `counting.py` has them. An absence counts once it is approved; a series gives way to a single
absence on its day.
"""

import datetime as dt
import uuid
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.platform.public import NonWorkingDay, get_only_active_location_id, location_non_working_days
from app.worktime.models.absence import AbsenceState, WorktimeAbsence
from app.worktime.models.break_history import WorktimeBreakMark
from app.worktime.models.category import WorktimeAbsenceCategory
from app.worktime.models.person import WorktimePerson
from app.worktime.models.presence import WorktimePresence, WorktimePresenceCorrection
from app.worktime.services.absence_periods import period_of
from app.worktime.services.break_calendar import BreakCalendar, break_calendar
from app.worktime.services.day_math import (
    DayAbsence,
    DayBreak,
    DayFacts,
    DayResult,
    ShortBreak,
    breaks_of,
    short_break,
    work_out,
)
from app.worktime.services.person_hours import PersonHours, people_hours


@dataclass(frozen=True)
class AbsenceEntry:
    row: WorktimeAbsence
    category: WorktimeAbsenceCategory


@dataclass(frozen=True)
class PersonRecord:
    """What stands about one person in the days asked for."""

    user_id: uuid.UUID
    hours: PersonHours
    _calendar: BreakCalendar
    _primary_location_id: uuid.UUID | None
    # The last word on each break of a day somebody said something about.
    _marks: Mapping[tuple[dt.date, uuid.UUID], WorktimeBreakMark]
    _non_working: Mapping[dt.date, Sequence[NonWorkingDay]]
    # By the start.
    _presences: Mapping[dt.date, Sequence[WorktimePresence]]
    # Of a presence, in the order they were made.
    _corrections: Mapping[uuid.UUID, Sequence[WorktimePresenceCorrection]]
    _absences: Sequence[AbsenceEntry] = field(default_factory=list)

    def non_working_on(self, day: dt.date) -> Sequence[NonWorkingDay]:
        return self._non_working.get(day, ())

    def presences_on(self, day: dt.date) -> Sequence[WorktimePresence]:
        return self._presences.get(day, ())

    def corrections_of(self, presence_id: uuid.UUID) -> Sequence[WorktimePresenceCorrection]:
        return self._corrections.get(presence_id, ())

    def absences_on(self, day: dt.date) -> list[AbsenceEntry]:
        found = [entry for entry in self._absences if period_of(entry.row).covers(day)]
        return [entry for entry in found if entry.row.weekdays is None] or found

    def mark_of(self, day: dt.date, break_id: uuid.UUID) -> WorktimeBreakMark | None:
        return self._marks.get((day, break_id))

    def result_on(self, day: dt.date, *, now: dt.datetime) -> DayResult:
        return work_out(self._facts_on(day), now=now)

    def breaks_on(self, day: dt.date, *, now: dt.datetime) -> list[DayBreak]:
        return breaks_of(self._facts_on(day), now=now)

    def short_break_on(self, day: dt.date, *, now: dt.datetime) -> ShortBreak | None:
        return short_break(self._facts_on(day), now=now)

    def _facts_on(self, day: dt.date) -> DayFacts:
        return DayFacts(
            day=day,
            known=self.hours.known(day),
            stamps=self.hours.stamps_on(day),
            hours=self.hours.on(day),
            breaks=self._calendar.on(day, self._primary_location_id),
            not_taken=[break_id for (of, break_id), said in self._marks.items() if of == day and not said.taken],
            non_working=self.non_working_on(day),
            presences=[(presence.started_at, presence.ended_at) for presence in self.presences_on(day)],
            absences=[
                DayAbsence(period_of(entry.row), entry.category.counts_as_working_time)
                for entry in self.absences_on(day)
            ],
        )


def days_between(first_day: dt.date, last_day: dt.date) -> list[dt.date]:
    return [first_day + dt.timedelta(days=n) for n in range((last_day - first_day).days + 1)]


def person_records(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    primary_location_of: Mapping[uuid.UUID, uuid.UUID | None],
    first_day: dt.date,
    last_day: dt.date,
) -> dict[uuid.UUID, PersonRecord]:
    """One record per user of `primary_location_of`, for the days from `first_day` to `last_day`."""

    if not primary_location_of:
        return {}
    user_ids = list(primary_location_of)
    hours = people_hours(db, dealership_id=dealership_id, user_ids=user_ids)

    presences: dict[uuid.UUID, dict[dt.date, list[WorktimePresence]]] = defaultdict(lambda: defaultdict(list))
    for user_id, presence in db.execute(
        select(WorktimePerson.user_id, WorktimePresence)
        .join(WorktimePresence, WorktimePresence.person_id == WorktimePerson.id)
        .where(
            WorktimePerson.tenant_id == dealership_id,
            WorktimePerson.user_id.in_(user_ids),
            WorktimePresence.day.between(first_day, last_day),
        )
        .order_by(WorktimePresence.started_at, WorktimePresence.id)
    ):
        presences[user_id][presence.day].append(presence)

    corrections: dict[uuid.UUID, list[WorktimePresenceCorrection]] = defaultdict(list)
    for correction in db.scalars(
        select(WorktimePresenceCorrection)
        .join(WorktimePresence, WorktimePresence.id == WorktimePresenceCorrection.presence_id)
        .join(WorktimePerson, WorktimePerson.id == WorktimePresence.person_id)
        .where(
            WorktimePerson.tenant_id == dealership_id,
            WorktimePerson.user_id.in_(user_ids),
            WorktimePresence.day.between(first_day, last_day),
        )
        .order_by(WorktimePresenceCorrection.corrected_at, WorktimePresenceCorrection.id)
    ):
        corrections[correction.presence_id].append(correction)

    marks: dict[uuid.UUID, dict[tuple[dt.date, uuid.UUID], WorktimeBreakMark]] = defaultdict(dict)
    for user_id, said in db.execute(
        select(WorktimePerson.user_id, WorktimeBreakMark)
        .join(WorktimeBreakMark, WorktimeBreakMark.person_id == WorktimePerson.id)
        .where(
            WorktimePerson.tenant_id == dealership_id,
            WorktimePerson.user_id.in_(user_ids),
            WorktimeBreakMark.day.between(first_day, last_day),
        )
        .order_by(WorktimeBreakMark.marked_at, WorktimeBreakMark.id)
    ):
        marks[user_id][said.day, said.break_id] = said

    absences: dict[uuid.UUID, list[AbsenceEntry]] = defaultdict(list)
    for row, category in db.execute(
        select(WorktimeAbsence, WorktimeAbsenceCategory)
        .join(WorktimeAbsenceCategory, WorktimeAbsenceCategory.id == WorktimeAbsence.category_id)
        .where(
            WorktimeAbsence.tenant_id == dealership_id,
            WorktimeAbsence.user_id.in_(user_ids),
            WorktimeAbsence.state == AbsenceState.APPROVED,
            WorktimeAbsence.first_day <= last_day,
            WorktimeAbsence.last_day >= first_day,
        )
        .order_by(WorktimeAbsence.first_day, WorktimeAbsence.starts_at.nulls_first(), WorktimeAbsence.id)
    ):
        absences[row.user_id].append(AbsenceEntry(row, category))

    only = get_only_active_location_id(db, dealership_id=dealership_id)
    place_of = {user_id: primary or only for user_id, primary in primary_location_of.items()}
    places = {place for place in place_of.values() if place is not None}
    free: dict[uuid.UUID, dict[dt.date, list[NonWorkingDay]]] = defaultdict(lambda: defaultdict(list))
    if places:
        found = location_non_working_days(
            db, dealership_id=dealership_id, location_ids=places, first_day=first_day, last_day=last_day
        )
        for place, entries in found.items():
            for entry in entries:
                free[place][entry.day].append(entry)

    calendar = break_calendar(db, dealership_id=dealership_id)

    def record(user_id: uuid.UUID, primary: uuid.UUID | None) -> PersonRecord:
        place = place_of[user_id]
        return PersonRecord(
            user_id=user_id,
            hours=hours[user_id],
            _calendar=calendar,
            _primary_location_id=primary,
            _marks=marks[user_id],
            _non_working=free[place] if place is not None else {},
            _presences=presences[user_id],
            _corrections=corrections,
            _absences=absences[user_id],
        )

    return {user_id: record(user_id, primary) for user_id, primary in primary_location_of.items()}
