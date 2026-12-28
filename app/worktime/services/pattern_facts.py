"""The fact `worktime.pattern.changed` (ADR-522 (4); KAN-1872): a person's working patterns changed.

Stated through the outbox in the write's own transaction, aggregate `person` (the `worktime_person`
row), tenant the Betrieb. The payload is the whole state after the write, so a consumer needs no
earlier fact and a repeated or late one is told by `version`:

- `userId`, `version` (the person's, one higher with every write);
- `patterns`, by first day: `validFrom`, `weekOneStartsOn` (the Monday of week 1), `twoWeeks` and
  `days`, by week and weekday: `week` (1 or 2), `weekday` (ISO), `startsAt`, `endsAt`,
  `secondStartsAt`, `secondEndsAt` (local times `HH:MM:SS`, the second pair or null).

A pattern without days is a person who does not work; before the first pattern, and with no pattern
at all, the hours are unknown. Whether the person stamps is not stated: no consumer uses it.
"""

import datetime as dt
from collections.abc import Sequence
from typing import Any

from sqlalchemy.orm import Session

from app.core.outbox import OutboxEvent, publish
from app.worktime.models.person import WorktimePerson
from app.worktime.services.rows import StoredPattern, stored_patterns
from app.worktime.services.weeks import monday_of

PATTERN_CHANGED_EVENT = "worktime.pattern.changed"


def _time(value: dt.time | None) -> str | None:
    return value.strftime("%H:%M:%S") if value is not None else None


def patterns_payload(patterns: Sequence[StoredPattern]) -> list[dict[str, Any]]:
    return [
        {
            "validFrom": pattern.row.valid_from.isoformat(),
            "weekOneStartsOn": monday_of(pattern.row.valid_from).isoformat(),
            "twoWeeks": pattern.row.two_weeks,
            "days": [
                {
                    "week": day.week,
                    "weekday": day.weekday,
                    "startsAt": _time(day.starts_at),
                    "endsAt": _time(day.ends_at),
                    "secondStartsAt": _time(day.second_starts_at),
                    "secondEndsAt": _time(day.second_ends_at),
                }
                for day in pattern.days
            ],
        }
        for pattern in patterns
    ]


def publish_pattern_changed(db: Session, person: WorktimePerson) -> None:
    """Adds and flushes; the caller's commit makes the write and its fact land together."""

    patterns = stored_patterns(db, [person.id])[person.id]
    publish(
        db,
        OutboxEvent(
            event_type=PATTERN_CHANGED_EVENT,
            tenant_id=person.tenant_id,
            producer="worktime",
            aggregate_type="person",
            aggregate_id=person.id,
            payload={
                "userId": str(person.user_id),
                "version": person.version,
                "patterns": patterns_payload(patterns),
            },
        ),
    )
