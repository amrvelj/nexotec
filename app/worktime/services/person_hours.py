"""Which hours a person works on a day (KAN-1873), from their stored patterns: the pattern in force
that day and, in a two-week rhythm, the week the day lies in."""

import datetime as dt
import uuid
from bisect import bisect_right
from collections.abc import Collection, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.person_day import Interval
from app.worktime.models.person import WorktimePerson
from app.worktime.services.rows import StoredPattern, stored_patterns
from app.worktime.services.weeks import DayHours, week_of


class PersonHours:
    def __init__(self, patterns: Sequence[StoredPattern]) -> None:
        """`patterns` by their first day, as `stored_patterns` hands them out."""

        self._starts = [pattern.row.valid_from for pattern in patterns]
        self._patterns = patterns
        self._days = [{(day.week, day.weekday): day for day in pattern.days} for pattern in patterns]

    def known(self, day: dt.date) -> bool:
        """Whether a pattern is in force. Without one the hours are unknown, which is not «does not work»."""

        return bisect_right(self._starts, day) > 0

    def stamps_on(self, day: dt.date) -> bool:
        """Whether the pattern in force says the person stamps; without one, no."""

        at = bisect_right(self._starts, day) - 1
        return at >= 0 and self._patterns[at].row.stamps

    def on(self, day: dt.date) -> DayHours | None:
        """None on a day without work and on one whose hours are unknown."""

        at = bisect_right(self._starts, day) - 1
        if at < 0:
            return None
        row = self._patterns[at].row
        week = week_of(row.valid_from, day) if row.two_weeks else 1
        return self._days[at].get((week, day.isoweekday()))

    def intervals_on(self, day: dt.date) -> list[Interval]:
        return intervals_of(self.on(day))


def intervals_of(hours: DayHours | None) -> list[Interval]:
    if hours is None:
        return []
    found = [(hours.starts_at, hours.ends_at)]
    if hours.second_starts_at is not None and hours.second_ends_at is not None:
        found.append((hours.second_starts_at, hours.second_ends_at))
    return found


def people_hours(
    db: Session, *, dealership_id: uuid.UUID, user_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, PersonHours]:
    """One entry per user asked for; three queries, however many they are."""

    user_of = {
        person_id: user_id
        for person_id, user_id in db.execute(
            select(WorktimePerson.id, WorktimePerson.user_id).where(
                WorktimePerson.tenant_id == dealership_id, WorktimePerson.user_id.in_(user_ids)
            )
        )
    }
    stored = stored_patterns(db, list(user_of)) if user_of else {}
    patterns = {user_of[person_id]: rows for person_id, rows in stored.items()}
    return {user_id: PersonHours(patterns.get(user_id, [])) for user_id in user_ids}


def person_hours(db: Session, *, dealership_id: uuid.UUID, user_id: uuid.UUID) -> PersonHours:
    return people_hours(db, dealership_id=dealership_id, user_ids=[user_id])[user_id]
