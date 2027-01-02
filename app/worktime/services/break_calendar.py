"""Which fixed breaks held on a day (KAN-1878): read from the states every write of a break leaves, so a break
changed or removed later never rewrites a past day. A change holds from the day it is saved, that day included.

What looks ahead (a template's hours, a person's pattern, the planner's `availability_of`) is measured with the
breaks as they stand now (`breaks.list_breaks`); what a day came to asks here.
"""

import datetime as dt
import uuid
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.worktime.models.break_history import WorktimeBreakState
from app.worktime.models.fixed_break import WorktimeBreak
from app.worktime.services import clock
from app.worktime.services.break_facts import weekdays_of
from app.worktime.services.weeks import UnpaidBreak


@dataclass(frozen=True)
class DatedBreak:
    """A break as it stood on some day."""

    id: uuid.UUID
    name: str
    weekdays: frozenset[int]
    starts_at: dt.time
    ends_at: dt.time
    counts_as_working_time: bool


def unpaid(breaks: Iterable[DatedBreak]) -> list[UnpaidBreak]:
    return [
        UnpaidBreak(rest.name, rest.weekdays, rest.starts_at, rest.ends_at)
        for rest in breaks
        if not rest.counts_as_working_time
    ]


class BreakCalendar:
    def __init__(self, states: Iterable[WorktimeBreakState]) -> None:
        by_break: dict[uuid.UUID, list[WorktimeBreakState]] = defaultdict(list)
        for state in states:
            by_break[state.break_id].append(state)
        # Of each break the latest first.
        self._states = [sorted(rows, key=lambda row: row.version, reverse=True) for rows in by_break.values()]
        self._first_days = sorted({row.valid_from for rows in self._states for row in rows}, reverse=True)
        self._known: dict[tuple[dt.date | None, uuid.UUID | None], list[DatedBreak]] = {}

    def on(self, day: dt.date, location_id: uuid.UUID | None) -> Sequence[DatedBreak]:
        """Those that held on `day` everywhere and at `location_id`, of any weekday, in the order of the day.
        None: only those that held everywhere."""

        since = next((first for first in self._first_days if first <= day), None)
        key = (since, location_id)
        if key not in self._known:
            held = (next((row for row in rows if row.valid_from <= day), None) for rows in self._states)
            self._known[key] = sorted(
                (
                    DatedBreak(
                        row.break_id,
                        row.name,
                        frozenset(weekdays_of(row.weekdays)),
                        row.starts_at,
                        row.ends_at,
                        row.counts_as_working_time,
                    )
                    for row in held
                    if row is not None and not row.removed and row.location_id in (None, location_id)
                ),
                key=lambda rest: (rest.starts_at, rest.ends_at, rest.name, rest.id),
            )
        return self._known[key]


def break_calendar(db: Session, *, dealership_id: uuid.UUID) -> BreakCalendar:
    """The Betrieb's breaks on any day; one query."""

    return BreakCalendar(db.scalars(select(WorktimeBreakState).where(WorktimeBreakState.tenant_id == dealership_id)))


def keep_state(db: Session, row: WorktimeBreak) -> None:
    """Keeps how the break stands after a write, from today on. The caller has flushed the row and holds the
    Betrieb's settings lock."""

    db.add(
        WorktimeBreakState(
            tenant_id=row.tenant_id,
            break_id=row.id,
            version=row.version,
            valid_from=clock.today(),
            removed=row.removed_at is not None,
            name=row.name,
            starts_at=row.starts_at,
            ends_at=row.ends_at,
            weekdays=row.weekdays,
            location_id=row.location_id,
            counts_as_working_time=row.counts_as_working_time,
        )
    )
    db.flush()
