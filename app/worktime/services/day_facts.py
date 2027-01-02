"""The fact `worktime.day.corrected` (ADR-522 (4), Z-RULE-1; KAN-1876): somebody else wrote a person's working time
of a day by hand. What the person writes for themselves is no fact: nobody has to be told of it.

Stated through the outbox in the write's own transaction, aggregate `presence`, tenant the Betrieb. The payload:
`presenceId`, `userId` (whose time it is), `day` (ISO, the day the presence started on), `kind` (`added` or `times`),
`correctedBy` and `correctedByName`. Neither the times nor the reason: both are in the correction, for who may read
the day.
"""

import uuid
from enum import StrEnum

from sqlalchemy.orm import Session

from app.core.outbox import OutboxEvent, publish
from app.worktime.models.presence import WorktimePresence

DAY_CORRECTED_EVENT = "worktime.day.corrected"


class DayCorrection(StrEnum):
    # A presence nobody stamped.
    ADDED = "added"
    # The start or the end of one that is there, a missing end given among them.
    TIMES = "times"


def publish_day_corrected(
    db: Session,
    presence: WorktimePresence,
    kind: DayCorrection,
    *,
    user_id: uuid.UUID,
    corrected_by: uuid.UUID,
    corrected_by_name: str,
) -> None:
    """Adds and flushes; the caller's commit makes the write and its fact land together."""

    publish(
        db,
        OutboxEvent(
            event_type=DAY_CORRECTED_EVENT,
            tenant_id=presence.tenant_id,
            producer="worktime",
            aggregate_type="presence",
            aggregate_id=presence.id,
            payload={
                "presenceId": str(presence.id),
                "userId": str(user_id),
                "day": presence.day.isoformat(),
                "kind": kind.value,
                "correctedBy": str(corrected_by),
                "correctedByName": corrected_by_name,
            },
        ),
    )
