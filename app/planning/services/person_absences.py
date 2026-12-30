"""Planning's own copy of the people's absences (`models/person_absence.py`; ADR-522 (4)): what the consumers keep
of `worktime.absence.requested`, `.approved`, `.changed` and `.cancelled`. All four state the whole absence, so one
function takes them and reads the state, never which fact it was. No request of the planner calls worktime.

Only an approved absence takes the person's time (`AbsenceCopy.approved`); a requested one is a hint, a refused or
withdrawn one is nothing."""

import datetime as dt
import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.core.person_day import DayPart, Interval, Period, days_of, instants, span_on, weekday_mask
from app.core.relative_dates import session_zone
from app.planning.models.person_absence import CopiedAbsenceState, PersonAbsence
from app.planning.services.locks import lock_bookings
from app.planning.services.person_hours import HoursPattern, local_intervals_on


@dataclass(frozen=True)
class AbsenceCopy:
    absence_id: uuid.UUID
    user_id: uuid.UUID
    state: CopiedAbsenceState
    period: Period
    category_label: dict[str, Any]
    # None: whoever may not see the category is told «Abwesend» and no more.
    everyone_label: dict[str, Any] | None

    @property
    def approved(self) -> bool:
        return self.state is CopiedAbsenceState.APPROVED


def _time(value: str | None) -> dt.time | None:
    return dt.time.fromisoformat(value) if value is not None else None


def _period_from_payload(stated: dict[str, Any]) -> Period:
    """Raises on one that cannot be."""

    return Period(
        first_day=dt.date.fromisoformat(stated["firstDay"]),
        last_day=dt.date.fromisoformat(stated["lastDay"]),
        weekdays=weekday_mask(stated["weekdays"]) if stated["weekdays"] is not None else None,
        excluded_days=frozenset(dt.date.fromisoformat(day) for day in stated["excludedDays"]),
        part=DayPart(stated["part"]),
        starts_at=_time(stated["startsAt"]),
        ends_at=_time(stated["endsAt"]),
    )


def copy_of(row: PersonAbsence) -> AbsenceCopy:
    return AbsenceCopy(
        absence_id=row.absence_id,
        user_id=row.user_id,
        state=row.state,
        period=Period(
            row.first_day,
            row.last_day,
            row.weekdays,
            frozenset(dt.date.fromisoformat(day) for day in row.excluded_days),
            row.part,
            row.starts_at,
            row.ends_at,
        ),
        category_label=row.category_label,
        everyone_label=row.everyone_label,
    )


def absences_of(
    db: Session, *, dealership_id: uuid.UUID, user_ids: Collection[uuid.UUID], first_day: dt.date, last_day: dt.date
) -> dict[uuid.UUID, list[AbsenceCopy]]:
    """Each user's approved and requested absences that reach into these days, by their first day. A series may
    still leave every one of them out: `span_on` decides."""

    found: dict[uuid.UUID, list[AbsenceCopy]] = {user_id: [] for user_id in user_ids}
    if found:
        rows = db.scalars(
            select(PersonAbsence)
            .where(
                PersonAbsence.tenant_id == dealership_id,
                PersonAbsence.user_id.in_(found),
                PersonAbsence.state.in_([CopiedAbsenceState.APPROVED, CopiedAbsenceState.REQUESTED]),
                PersonAbsence.first_day <= last_day,
                PersonAbsence.last_day >= first_day,
            )
            .order_by(PersonAbsence.first_day, PersonAbsence.absence_id)
            .execution_options(populate_existing=True)
        )
        for row in rows:
            found[row.user_id].append(copy_of(row))
    return found


def taken_during(
    day: dt.date, intervals: Sequence[Interval], starts_at: dt.datetime, ends_at: dt.datetime
) -> bool:
    """Whether what an absence covers of `day` takes any of `[starts_at, ends_at)`."""

    return any(start < ends_at and starts_at < end for start, end in instants(day, intervals))


def absent_during(
    absence: AbsenceCopy, patterns: Sequence[HoursPattern], starts_at: dt.datetime, ends_at: dt.datetime
) -> bool:
    """Whether an approved absence takes any of `[starts_at, ends_at)`. Its half days follow the person's working
    hours of the day."""

    if not absence.approved:
        return False
    zone = session_zone()
    for day in days_of(absence.period, starts_at.astimezone(zone).date(), ends_at.astimezone(zone).date()):
        taken = span_on(absence.period, day, local_intervals_on(patterns, day) or [])
        if taken_during(day, taken, starts_at, ends_at):
            return True
    return False


def apply_absence(
    db: Session, *, dealership_id: uuid.UUID, payload: dict[str, Any]
) -> tuple[AbsenceCopy | None, AbsenceCopy | None]:
    """Keeps the absence as stated unless a newer version is held. Returns the copy before and after; both None when
    the fact is an older one. The same version is written again, so a restatement repairs a damaged copy.

    Under the Betrieb's booking lock: of two facts at once the older never wins, and a booking being judged is
    either judged against the absence or already there when the absence arrives. Raises on a payload that is no
    absence; flushes, and the consumer's harness commits."""

    stated = AbsenceCopy(
        absence_id=uuid.UUID(payload["absenceId"]),
        user_id=uuid.UUID(payload["userId"]),
        state=CopiedAbsenceState(payload["state"]),
        period=_period_from_payload(payload["period"]),
        category_label=payload["categoryLabel"],
        everyone_label=payload["everyoneLabel"],
    )
    version = payload["version"]
    lock_bookings(db, dealership_id)
    row = db.scalar(
        select(PersonAbsence)
        .where(PersonAbsence.tenant_id == dealership_id, PersonAbsence.absence_id == stated.absence_id)
        .execution_options(populate_existing=True)
    )
    if row is None:
        before = None
        row = PersonAbsence(tenant_id=dealership_id, absence_id=stated.absence_id)
        db.add(row)
    elif row.source_version > version:
        return None, None
    else:
        before = copy_of(row)
    row.source_version = version
    row.user_id = stated.user_id
    row.state = stated.state
    row.category_label = stated.category_label
    row.everyone_label = stated.everyone_label
    row.first_day = stated.period.first_day
    row.last_day = stated.period.last_day
    row.weekdays = stated.period.weekdays
    row.excluded_days = sorted(day.isoformat() for day in stated.period.excluded_days)
    row.part = stated.period.part
    row.starts_at = stated.period.starts_at
    row.ends_at = stated.period.ends_at
    row.applied_at = utcnow()
    db.flush()
    return before, stated
