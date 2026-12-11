"""Support for KAN-866's tests and its redelivery fixture: Aftersales' fact that
a change of an order released planner bookings, from the real producer
(`booking_releases._publish_decided`), for an order whose responsible advisor is
`advisor_id`."""

import uuid

from sqlalchemy import select

from app.aftersales.models.order_planning import ReleaseCause, ServiceOrderBookingRelease
from app.aftersales.models.service_order import ServiceOrder
from app.aftersales.services import booking_releases
from app.core.base import utcnow
from app.core.outbox_model import OutboxMessage
from tests.aftersales.service_order_support import insert_order
from tests.workshop_job_stopped_support import addition_job


def make_released_fact(
    db_session,
    dealership_id: uuid.UUID,
    *,
    advisor_id: uuid.UUID | None,
    decided_by: uuid.UUID | None,
    cause: ReleaseCause = ReleaseCause.JOB_DECLINED,
    bookings: int = 2,
    job_name: str = "Bremsen vorne",
    addition_number: int | None = None,
) -> OutboxMessage:
    order_id = insert_order(db_session, tenant_id=dealership_id, contact_id=uuid.uuid4(), vehicle_id=uuid.uuid4())
    order = db_session.get(ServiceOrder, order_id)
    order.advisor_user_id = advisor_id
    order.advisor_label = "Sandra Kundendienst" if advisor_id else None
    order.advisor_label_refreshed_at = utcnow() if advisor_id else None
    job = addition_job(db_session, dealership_id, order.id, name=job_name, addition_number=addition_number)
    rows = [
        ServiceOrderBookingRelease(
            tenant_id=dealership_id, service_order_id=order.id, job_id=job.id, booking_id=uuid.uuid4(), cause=cause,
            requested_at=utcnow(), requested_by=decided_by, attempts=0,
        )
        for _ in range(bookings)
    ]
    db_session.add_all(rows)
    db_session.flush()
    booking_releases._publish_decided(
        db_session, order=order, cause=cause, actor_id=decided_by, job_id=job.id, rows=rows
    )
    db_session.commit()
    return db_session.scalars(
        select(OutboxMessage).where(
            OutboxMessage.event_type == booking_releases.DECIDED_EVENT, OutboxMessage.aggregate_id == rows[0].id
        )
    ).one()
