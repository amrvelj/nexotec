"""Support for KAN-861's tests and its redelivery fixture: a technician of a
Betrieb, and Aftersales' stopped-job fact from the real producer
(`answers._publish_stopped`) naming the people whose clocks stopped."""

import uuid

from sqlalchemy import select

from app.aftersales.models.service_order import ServiceOrder, ServiceOrderJob
from app.aftersales.services import answers
from app.aftersales.services.work_guard import ClockedPerson
from app.core.base import utcnow
from app.core.outbox_model import OutboxMessage
from app.platform.identity.models.user import User, UserRole, UserStatus
from tests.aftersales.service_order_support import insert_order


def technician(db_session, dealership_id, *, status=UserStatus.ACTIVE, name="Tom") -> User:
    user = User(
        tenant_id=dealership_id,
        first_name=name,
        last_name="Technik",
        email=f"t-{uuid.uuid4().hex[:8]}@example.ch",
        role=UserRole.SALES,
        access_roles=["technician"],
        is_dealer_manager=False,
        status=status,
        auth_identity_id=str(uuid.uuid4()),
    )
    db_session.add(user)
    db_session.commit()
    return user


def make_stopped_fact(db_session, dealership_id, people: list[uuid.UUID], *, job_name="Bremsen vorne") -> OutboxMessage:
    """The real producer's fact for a job stopped with clocks of `people` on it."""

    order_id = insert_order(db_session, tenant_id=dealership_id, contact_id=uuid.uuid4(), vehicle_id=uuid.uuid4())
    order = db_session.get(ServiceOrder, order_id)
    now = utcnow()
    job = ServiceOrderJob(
        tenant_id=dealership_id,
        service_order_id=order.id,
        sort_index=0,
        name=job_name,
        stopped_at=now,
        stopped_by=uuid.uuid4(),
        hours_billed=False,
    )
    db_session.add(job)
    db_session.flush()
    answers._publish_stopped(
        db_session, order=order, job=job, people=[ClockedPerson(user_id=p, label="x") for p in people]
    )
    db_session.commit()
    return db_session.scalars(
        select(OutboxMessage).where(
            OutboxMessage.event_type == answers.JOB_STOPPED_EVENT, OutboxMessage.aggregate_id == job.id
        )
    ).one()
