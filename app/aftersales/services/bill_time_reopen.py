"""More time clocked reopens a chosen time to bill (KAN-895; Anto, 2026-12-10, ruling 233 on
the slice 1 page, sections 3.3 and 9).

The desk may choose the time to bill of an open labour position once time was clocked on it
(table 3.3, «done, or open with time clocked»). A clock started on such a position runs as
normal — the technician is never refused — and in the same write the choice is set aside; so is
the choice of a position whose running clock ends (by the person, by his next start, by «done»,
by the customer's stop), since that clock ran on after the choice. The order's history says
«Angerechnete Zeit wieder offen — es wurde weiter gestempelt» (`ACTION`), with what was chosen
and whether the clock started or stopped; the desk chooses again at the close.

Like a correction's reopening (decision 81, `billing.reopen_after_correction`), it does not move
the order's version: a clock never does (KAN-814), so the desk's open order does not go stale
while technicians clock. Inside the caller's transaction, which holds the order's row; does not
commit.
"""

from __future__ import annotations

import enum
import uuid
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.aftersales.models.service_billing import ServiceOrderTimeToBill
from app.aftersales.models.service_order import ServiceOrderPosition
from app.aftersales.services.service_order import ENTITY_TYPE
from app.core.audit import record_audit_event

# The audit column holds 32 characters: «the time to bill, clocked on».
ACTION = "service_order_bill_time_clocked"


class ClockEvent(enum.StrEnum):
    STARTED = "clock_started"
    STOPPED = "clock_stopped"


def reopen_after_clock(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    order_id: uuid.UUID,
    position_ids: Iterable[uuid.UUID],
    actor_id: uuid.UUID | None,
    event: ClockEvent,
) -> list[dict[str, str]]:
    """Sets aside the chosen time to bill of each of `position_ids` (positions of `order_id`)
    that has one, each named in the order's history. Answers what was chosen, per position."""

    wanted = sorted(set(position_ids))
    if not wanted:
        return []
    rows = list(
        db.scalars(
            select(ServiceOrderTimeToBill)
            .where(
                ServiceOrderTimeToBill.tenant_id == tenant_id,
                ServiceOrderTimeToBill.service_order_id == order_id,
                ServiceOrderTimeToBill.position_id.in_(wanted),
            )
            .order_by(ServiceOrderTimeToBill.position_id)
        )
    )
    texts = dict(
        db.execute(
            select(ServiceOrderPosition.id, ServiceOrderPosition.text).where(
                ServiceOrderPosition.id.in_([row.position_id for row in rows])
            )
        ).tuples().all()
    ) if rows else {}
    reopened: list[dict[str, str]] = []
    for row in rows:
        # `billing._drop_choice`'s record and the position's text (billing imports `clocks`, which
        # calls this, so it cannot be imported here).
        text = texts.get(row.position_id) or ""
        before = {"positionId": str(row.position_id), "text": text, "choice": row.choice.value, "minutes": str(row.minutes)}
        db.delete(row)
        record_audit_event(
            db,
            entity_type=ENTITY_TYPE,
            entity_id=order_id,
            tenant_id=tenant_id,
            action=ACTION,
            actor_id=actor_id,
            before=before,
            # The position's text names it in the history, as the choice's own row does (on both
            # sides, so the history shows no change of it).
            after={"positionId": str(row.position_id), "text": text, "event": event.value},
        )
        reopened.append(before)
    if rows:
        db.flush()
    return reopened
