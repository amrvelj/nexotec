"""Stored days and patterns as plain values, shared by the templates, the patterns and the fact."""

import uuid
from collections import defaultdict
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.worktime.models.day_hours import DayHoursMixin
from app.worktime.models.pattern import WorktimePattern, WorktimePatternDay
from app.worktime.services.weeks import DayHours


@dataclass(frozen=True)
class StoredPattern:
    row: WorktimePattern
    days: list[DayHours]


def day_hours_of(row: DayHoursMixin) -> DayHours:
    return DayHours(row.week, row.weekday, row.starts_at, row.ends_at, row.second_starts_at, row.second_ends_at)


def audited_days(days: Sequence[DayHours]) -> list[dict[str, Any]]:
    """The days as an audit row keeps them."""

    return [
        {
            "week": day.week,
            "weekday": day.weekday,
            "startsAt": day.starts_at.strftime("%H:%M"),
            "endsAt": day.ends_at.strftime("%H:%M"),
            "secondStartsAt": day.second_starts_at.strftime("%H:%M") if day.second_starts_at else None,
            "secondEndsAt": day.second_ends_at.strftime("%H:%M") if day.second_ends_at else None,
        }
        for day in days
    ]


def stored_patterns(db: Session, person_ids: Collection[uuid.UUID]) -> dict[uuid.UUID, list[StoredPattern]]:
    """Each person's patterns by their first day, each with its days in order."""

    days: dict[uuid.UUID, list[DayHours]] = defaultdict(list)
    for day in db.scalars(
        select(WorktimePatternDay)
        .join(WorktimePattern, WorktimePattern.id == WorktimePatternDay.pattern_id)
        .where(WorktimePattern.person_id.in_(person_ids))
        .order_by(WorktimePatternDay.week, WorktimePatternDay.weekday)
    ):
        days[day.pattern_id].append(day_hours_of(day))
    found: dict[uuid.UUID, list[StoredPattern]] = defaultdict(list)
    for row in db.scalars(
        select(WorktimePattern).where(WorktimePattern.person_id.in_(person_ids)).order_by(WorktimePattern.valid_from)
    ):
        found[row.person_id].append(StoredPattern(row, days[row.id]))
    return found
