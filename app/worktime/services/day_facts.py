"""The fact `worktime.day.corrected` (ADR-522 (4), Z-RULE-1; KAN-1876): somebody else wrote a person's working time
of a day by hand, or said that a break of it was not
taken, or was after all (KAN-1878). What the person writes for themselves is no fact: nobody has to be told of it.

Stated through the outbox in the write's own transaction, aggregate `presence` or
`break_mark`, tenant the Betrieb. The payload: `presenceId` and `breakMarkId` (one of them, the other null),
`userId` (whose time it is), `day` (ISO, of a presence the day it started on), `kind` (`added`, `times` or
`break`),
`correctedBy` and `correctedByName`. Neither the times, the reason nor the break: they are read in the day, by
who may open it.
"""

import uuid
from enum import StrEnum

from sqlalchemy.orm import Session

from app.core.outbox import OutboxEvent, publish
from app.worktime.models.break_history import WorktimeBreakMark
from app.worktime.models.presence import WorktimePresence

DAY_CORRECTED_EVENT = "worktime.day.corrected"


class DayCorrection(StrEnum):
    # A presence nobody stamped.
    ADDED = "added"
    # The start or the end of one that is there, a missing end given among them.
    TIMES = "times"
    # «Pause nicht gemacht», or that taken back.
    BREAK = "break"


def publish_day_corrected(
    db: Session,
    written: WorktimePresence | WorktimeBreakMark,
    kind: DayCorrection,
    *,
    user_id: uuid.UUID,
    corrected_by: uuid.UUID,
    corrected_by_name: str,
) -> None:
    """Adds and flushes; the caller's commit makes the write and its fact land together."""

    presence_id = str(written.id) if isinstance(written, WorktimePresence) else None
    publish(
        db,
        OutboxEvent(
            event_type=DAY_CORRECTED_EVENT,
            tenant_id=written.tenant_id,
            producer="worktime",
            aggregate_type="presence" if presence_id is not None else "break_mark",
            aggregate_id=written.id,
            payload={
                "presenceId": presence_id,
                "breakMarkId": str(written.id) if presence_id is None else None,
                "userId": str(user_id),
                "day": written.day.isoformat(),
                "kind": kind.value,
                "correctedBy": str(corrected_by),
                "correctedByName": corrected_by_name,
            },
        ),
    )
