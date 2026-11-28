"""KAN-861 (ruling 48, ADR-172): the technicians whose clocks a stopped job
ended are told, through platform's staff notification.

Aftersales states the fact `aftersales.service_order_job.stopped` in the
stop's own transaction (`answers._publish_stopped`, the real producer used
here) and never calls `notify`; platform's consumer raises
`assignment.workshop_job_stopped` for each person the fact names, linking to
the order. Until KAN-814 gives the clock a body nobody is clocked, so the
people are handed to the producer directly.
"""

import uuid

from sqlalchemy import select

from app.aftersales.models.service_order import ServiceOrderJob
from app.aftersales.services import answers
from app.aftersales.services.work_guard import ClockedPerson
from app.core.base import utcnow
from app.core.outbox_model import OutboxMessage
from app.platform.consumers import handle_service_order_job_stopped_message
from app.platform.identity.models.notification import (
    Notification,
    NotificationFamily,
    NotificationTiming,
    UserNotificationPreference,
)
from app.platform.identity.models.user import User, UserRole, UserStatus
from app.platform.identity.services import notification_catalogue
from app.platform.identity.services.notification_catalogue import NotificationEventCode
from tests.aftersales.service_order_support import insert_order
from tests.inventory.test_inventory_invoicing_gate import _make_dealership


def _technician(db_session, dealership_id, *, status=UserStatus.ACTIVE, name="Tom") -> User:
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
    from app.aftersales.models.service_order import ServiceOrder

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


def _rows(db_session, order_id) -> list[Notification]:
    return list(db_session.scalars(select(Notification).where(Notification.subject_id == order_id)))


def test_each_person_whose_clock_stopped_is_told_once_with_a_link_to_the_order(db_session):
    dealership = _make_dealership(db_session)
    tom, ana = _technician(db_session, dealership.id), _technician(db_session, dealership.id, name="Ana")
    _technician(db_session, dealership.id, name="Not clocked")
    message = make_stopped_fact(db_session, dealership.id, [tom.id, ana.id, tom.id])
    order_id = uuid.UUID(message.payload["serviceOrderId"])

    handle_service_order_job_stopped_message(db_session, message)
    db_session.commit()

    rows = _rows(db_session, order_id)
    assert sorted(r.user_id for r in rows) == sorted([tom.id, ana.id])  # one each, a repeated name once
    for row in rows:
        assert row.event_code == "assignment.workshop_job_stopped"
        assert row.dealership_id == dealership.id
        assert row.subject_type == "service_order"
        assert row.link == f"/aftersales/orders/{order_id}"
        assert row.params == {"orderNumber": message.payload["orderNumber"], "jobName": "Bremsen vorne"}
        assert row.delivered_at is not None  # immediate by default


def test_an_empty_people_list_tells_nobody(db_session):
    dealership = _make_dealership(db_session)
    _technician(db_session, dealership.id)
    message = make_stopped_fact(db_session, dealership.id, [])

    handle_service_order_job_stopped_message(db_session, message)
    db_session.commit()

    assert _rows(db_session, uuid.UUID(message.payload["serviceOrderId"])) == []


def test_a_redelivered_fact_tells_nobody_twice(db_session, engine):
    from sqlalchemy.orm import sessionmaker

    from app.core.outbox_transport import InProcessTransport

    dealership = _make_dealership(db_session)
    tom = _technician(db_session, dealership.id)
    message = make_stopped_fact(db_session, dealership.id, [tom.id])
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    transport = InProcessTransport(factory)
    transport.register(
        answers.JOB_STOPPED_EVENT,
        consumer_name="platform.assignment_notification_on_workshop_job_stopped",
        handler=handle_service_order_job_stopped_message,
    )

    transport.deliver(message)
    transport.deliver(message)
    db_session.expire_all()

    assert [r.user_id for r in _rows(db_session, uuid.UUID(message.payload["serviceOrderId"]))] == [tom.id]


def test_nobody_outside_the_betrieb_and_no_deactivated_user_is_told(db_session):
    dealership, other = _make_dealership(db_session), _make_dealership(db_session)
    tom = _technician(db_session, dealership.id)
    gone = _technician(db_session, dealership.id, status=UserStatus.DEACTIVATED, name="Gone")
    stranger = _technician(db_session, other.id, name="Stranger")
    message = make_stopped_fact(db_session, dealership.id, [tom.id, gone.id, stranger.id])

    handle_service_order_job_stopped_message(db_session, message)
    db_session.commit()

    assert [r.user_id for r in _rows(db_session, uuid.UUID(message.payload["serviceOrderId"]))] == [tom.id]


def test_a_person_who_switched_the_assignment_family_off_gets_nothing(db_session):
    dealership = _make_dealership(db_session)
    tom = _technician(db_session, dealership.id)
    db_session.add(
        UserNotificationPreference(
            user_id=tom.id,
            family=NotificationFamily.ASSIGNMENT,
            timing=NotificationTiming.OFF,
            in_app=True,
            push=True,
        )
    )
    db_session.commit()
    message = make_stopped_fact(db_session, dealership.id, [tom.id])

    handle_service_order_job_stopped_message(db_session, message)
    db_session.commit()

    assert _rows(db_session, uuid.UUID(message.payload["serviceOrderId"])) == []


def test_a_long_job_name_is_cut_to_the_parameter_bound(db_session):
    dealership = _make_dealership(db_session)
    tom = _technician(db_session, dealership.id)
    message = make_stopped_fact(db_session, dealership.id, [tom.id], job_name="Ö" * 200)

    handle_service_order_job_stopped_message(db_session, message)
    db_session.commit()

    (row,) = _rows(db_session, uuid.UUID(message.payload["serviceOrderId"]))
    assert row.params["jobName"] == "Ö" * 64


def test_the_code_is_the_assignment_familys_switchable_immediate_event():
    spec = notification_catalogue.BY_CODE[NotificationEventCode.WORKSHOP_JOB_STOPPED.value]
    assert spec.family is NotificationFamily.ASSIGNMENT
    assert spec.default_timing is NotificationTiming.IMMEDIATE
    assert spec.switchable is True
    assert set(spec.push_title) == set(notification_catalogue.LANGUAGES)
