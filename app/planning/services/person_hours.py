"""A person's working hours as the planner reads them, from planning's own copy of worktime's
patterns (`models/person_hours.py`; ADR-522 (3)). No request of the planner calls worktime.

A pattern holds from its first day until the next one starts. Three answers for a day, never merged:
no pattern in force — the hours are unknown; a pattern without hours that day — the person is off;
else the day's one or two intervals of local wall-clock time (Europe/Zurich).
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.core.person_day import Interval, instants
from app.core.uuid7 import uuid7
from app.planning.models.person_hours import PersonHours


@dataclass(frozen=True)
class HoursDay:
    # 1, or 2 for the second week of a two-week pattern.
    week: int
    # ISO: 1 = Monday … 7 = Sunday.
    weekday: int
    starts_at: dt.time
    ends_at: dt.time
    second_starts_at: dt.time | None = None
    second_ends_at: dt.time | None = None


@dataclass(frozen=True)
class HoursPattern:
    valid_from: dt.date
    # The Monday of week 1.
    week_one_starts_on: dt.date
    two_weeks: bool
    days: tuple[HoursDay, ...]

    def week_of(self, day: dt.date) -> int:
        if not self.two_weeks:
            return 1
        return 1 + ((day - self.week_one_starts_on).days // 7) % 2


def _time(value: str | None) -> dt.time | None:
    return dt.time.fromisoformat(value) if value is not None else None


def patterns_from_payload(payload: Sequence[dict[str, Any]]) -> list[HoursPattern]:
    """The fact's `patterns`, by first day. Raises on a payload that is not one."""

    found = [
        HoursPattern(
            valid_from=dt.date.fromisoformat(pattern["validFrom"]),
            week_one_starts_on=dt.date.fromisoformat(pattern["weekOneStartsOn"]),
            two_weeks=pattern["twoWeeks"],
            days=tuple(
                HoursDay(
                    week=day["week"],
                    weekday=day["weekday"],
                    starts_at=dt.time.fromisoformat(day["startsAt"]),
                    ends_at=dt.time.fromisoformat(day["endsAt"]),
                    second_starts_at=_time(day["secondStartsAt"]),
                    second_ends_at=_time(day["secondEndsAt"]),
                )
                for day in pattern["days"]
            ),
        )
        for pattern in payload
    ]
    return sorted(found, key=lambda pattern: pattern.valid_from)


def pattern_in_force(patterns: Sequence[HoursPattern], day: dt.date) -> HoursPattern | None:
    """The latest pattern that has started by `day`; None: the hours are unknown."""

    started = [pattern for pattern in patterns if pattern.valid_from <= day]
    return max(started, key=lambda pattern: pattern.valid_from, default=None)


def hours_on(pattern: HoursPattern, day: dt.date) -> HoursDay | None:
    """The hours of a pattern in force on `day`; None: off that day."""

    week, weekday = pattern.week_of(day), day.isoweekday()
    return next((hours for hours in pattern.days if (hours.week, hours.weekday) == (week, weekday)), None)


def local_intervals_on(patterns: Sequence[HoursPattern], day: dt.date) -> list[Interval] | None:
    """The working hours of `day` by the wall clock; [] when the person is off, None when the hours are unknown."""

    pattern = pattern_in_force(patterns, day)
    if pattern is None:
        return None
    hours = hours_on(pattern, day)
    if hours is None:
        return []
    found = [(hours.starts_at, hours.ends_at)]
    if hours.second_starts_at is not None and hours.second_ends_at is not None:
        found.append((hours.second_starts_at, hours.second_ends_at))
    return found


def intervals_on(patterns: Sequence[HoursPattern], day: dt.date) -> list[tuple[dt.datetime, dt.datetime]] | None:
    """`local_intervals_on` as UTC instants. The warning and the planner's hatching both read this, so they
    cannot disagree. Hours the clock change swallows whole are no interval."""

    hours = local_intervals_on(patterns, day)
    return None if hours is None else instants(day, hours)


def patterns_of(
    db: Session, *, dealership_id: uuid.UUID, user_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, list[HoursPattern]]:
    """Each user's patterns by first day; an empty list where the hours are unknown."""

    found: dict[uuid.UUID, list[HoursPattern]] = {user_id: [] for user_id in user_ids}
    if found:
        rows = db.execute(
            select(PersonHours.user_id, PersonHours.patterns).where(
                PersonHours.tenant_id == dealership_id, PersonHours.user_id.in_(found)
            )
        )
        for user_id, patterns in rows:
            found[user_id] = patterns_from_payload(patterns)
    return found


def apply_person_hours(
    db: Session, *, dealership_id: uuid.UUID, user_id: uuid.UUID, version: int, patterns: list[dict[str, Any]]
) -> bool:
    """Keeps the owner's whole state unless a newer one is already held. The same version is written
    again, so a restatement repairs a damaged copy. One statement, so two facts applied at once
    cannot leave the older one. Flushes nothing else; the consumer's harness commits."""

    patterns_from_payload(patterns)  # a malformed fact fails here, never in the planner
    insert = postgresql_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    statement = insert(PersonHours).values(
        id=uuid7(),
        tenant_id=dealership_id,
        user_id=user_id,
        source_version=version,
        patterns=patterns,
        applied_at=utcnow(),
    )
    applied = db.scalar(
        statement.on_conflict_do_update(
            index_elements=["tenant_id", "user_id"],
            set_={
                "source_version": statement.excluded.source_version,
                "patterns": statement.excluded.patterns,
                "applied_at": statement.excluded.applied_at,
            },
            where=PersonHours.source_version <= statement.excluded.source_version,
        ).returning(PersonHours.id)
    )
    return applied is not None
