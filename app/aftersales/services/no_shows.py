"""«Nicht erschienen» as a record (KAN-812, criterion 4; decision 323).

A no-show is a state of the appointment, never a flag at a booking: it
begins when somebody marks it after the drop-off time has passed
(`appointment.mark_no_show`) and ends when the order gets a new date, when
the car is received or when the order is cancelled. One is open per order at
a time (`uq_service_order_no_show_open`); every one, ended or not, stays —
it is the order's history of missed appointments.

This module reads and ends; it never commits and writes no order history
row of its own beyond the end's audit entry — the change that ends it (a new
date, the reception, the cancellation) records the order's change and moves
its version.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.aftersales.models.order_planning import NoShowEnd, ServiceOrderNoShow
from app.aftersales.models.service_order import ServiceOrder
from app.core.audit import record_audit_event
from app.core.base import utcnow

ENTITY_TYPE = "service_order"


def open_no_show(db: Session, order_id: uuid.UUID, *, lock: bool = False) -> ServiceOrderNoShow | None:
    stmt = select(ServiceOrderNoShow).where(
        ServiceOrderNoShow.service_order_id == order_id, ServiceOrderNoShow.ended_at.is_(None)
    )
    if lock:
        stmt = stmt.with_for_update()
    return db.scalar(stmt)


def history(db: Session, order_id: uuid.UUID) -> list[ServiceOrderNoShow]:
    return list(
        db.scalars(
            select(ServiceOrderNoShow)
            .where(ServiceOrderNoShow.service_order_id == order_id)
            .order_by(ServiceOrderNoShow.marked_at, ServiceOrderNoShow.id)
        )
    )


def end_open(db: Session, order: ServiceOrder, *, reason: NoShowEnd, actor_id: uuid.UUID | None) -> bool:
    """Ends the order's open no-show, if it has one (decision 323). The caller
    holds the order's row lock and commits. Returns whether one ended."""

    current = open_no_show(db, order.id, lock=True)
    if current is None:
        return False
    current.ended_at = utcnow()
    current.ended_by = actor_id
    current.ended_reason = reason
    current.updated_by = actor_id
    record_audit_event(
        db,
        entity_type=ENTITY_TYPE,
        entity_id=order.id,
        tenant_id=order.tenant_id,
        action="service_order_no_show_ended",
        actor_id=actor_id,
        before={"noShowId": str(current.id), "markedAt": current.marked_at.isoformat()},
        after={"noShowId": str(current.id), "endedReason": reason.value},
    )
    db.flush()
    return True
