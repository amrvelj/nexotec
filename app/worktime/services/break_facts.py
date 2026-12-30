"""The fact `worktime.break.changed` (ADR-522 (4); KAN-1874): a fixed break was entered, changed or removed.

Stated through the outbox in the write's own transaction, aggregate `break`, tenant the Betrieb. The payload is
the whole break after the write, so a consumer needs no earlier fact and a repeated or late one is told by
`version`: `breakId`, `version`, `removed`, `name`, `startsAt` and `endsAt` (local times `HH:MM:SS`), `weekdays`
(ISO numbers in order), `locationId` (null: every location) and `countsAsWorkingTime`.

A removed break is stated as it last stood, with `removed` and one version more than it had: whoever keeps a
copy then knows an older fact that arrives later for what it is.
"""

from sqlalchemy.orm import Session

from app.core.outbox import OutboxEvent, publish
from app.worktime.models.fixed_break import WorktimeBreak

BREAK_CHANGED_EVENT = "worktime.break.changed"


def weekdays_of(row: WorktimeBreak) -> list[int]:
    return [weekday for weekday in range(1, 8) if row.weekdays & 1 << (weekday - 1)]


def publish_break_changed(db: Session, row: WorktimeBreak, *, removed: bool = False) -> None:
    """Adds and flushes; the caller's commit makes the write and its fact land together."""

    publish(
        db,
        OutboxEvent(
            event_type=BREAK_CHANGED_EVENT,
            tenant_id=row.tenant_id,
            producer="worktime",
            aggregate_type="break",
            aggregate_id=row.id,
            payload={
                "breakId": str(row.id),
                "version": row.version + 1 if removed else row.version,
                "removed": removed,
                "name": row.name,
                "startsAt": row.starts_at.strftime("%H:%M:%S"),
                "endsAt": row.ends_at.strftime("%H:%M:%S"),
                "weekdays": weekdays_of(row),
                "locationId": str(row.location_id) if row.location_id is not None else None,
                "countsAsWorkingTime": row.counts_as_working_time,
            },
        ),
    )
