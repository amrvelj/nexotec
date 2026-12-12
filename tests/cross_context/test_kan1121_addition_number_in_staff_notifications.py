"""KAN-1121 (ADR-345 follow-up): the Aftersales facts that become staff notifications name an addition
job «Ergänzung n» by its plain name *and* its n, so the notification can say «Ergänzung n: <name>» in
the reader's language and a technician told about «Bremsen vorne» can tell the addition from the
accepted job.

- Each fact carries `jobAdditionNumber` beside `jobName` (an additive payload key; null on any other
  job): the job stopped, the position done, a clock corrected or added, a planner release decided —
  each from its real producer.
- Platform's consumers put it into the notification's parameters beside `jobName`, never a composed
  text (the language is the reader's, the SPA's to word). A job that is no addition carries none.
- A fact stated before the key existed (a pending outbox row) is told exactly as before.

Cross-context: Aftersales' producers write the facts, platform's consumers raise the notifications.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.aftersales.models.order_planning import ReleaseCause, ServiceOrderBookingRelease
from app.aftersales.models.service_order import ServiceOrder
from app.aftersales.services import booking_releases
from app.core.base import utcnow
from app.core.outbox_model import OutboxMessage
from app.platform.consumers import (
    handle_service_order_booking_release_decided_message,
    handle_service_order_job_stopped_message,
    handle_service_order_position_done_message,
)
from app.platform.identity.models.notification import Notification
from tests.aftersales.service_order_support import insert_order
from tests.bookings_released_support import make_released_fact
from tests.inventory.test_inventory_invoicing_gate import _make_dealership
from tests.workshop_job_stopped_support import (
    make_clock_added_fact,
    make_clock_corrected_fact,
    make_position_done_fact,
    make_stopped_fact,
    technician,
)


def _told(db_session, user_id: uuid.UUID) -> Notification:
    (notice,) = db_session.scalars(select(Notification).where(Notification.user_id == user_id))
    return notice


def _facts(db_session, dealership_id, person: uuid.UUID, addition_number: int | None) -> dict[str, dict]:
    other = uuid.uuid4()
    return {
        "stopped": make_stopped_fact(db_session, dealership_id, [person], addition_number=addition_number).payload,
        "done": make_position_done_fact(
            db_session, dealership_id, done_by=other, people=[person], addition_number=addition_number
        ).payload,
        "corrected": make_clock_corrected_fact(
            db_session, dealership_id, person=person, corrected_by=other, addition_number=addition_number
        ).payload,
        "added": make_clock_added_fact(
            db_session, dealership_id, person=person, recorded_by=other, addition_number=addition_number
        ).payload,
        "released": make_released_fact(
            db_session, dealership_id, advisor_id=person, decided_by=other, addition_number=addition_number
        ).payload,
    }


@pytest.mark.parametrize("addition_number", [1, None])
def test_every_fact_carries_the_addition_number_beside_the_plain_name(db_session, addition_number):
    dealership = _make_dealership(db_session)
    tom = technician(db_session, dealership.id)

    for fact, payload in _facts(db_session, dealership.id, tom.id, addition_number).items():
        assert payload["jobName"] == "Bremsen vorne", fact  # the plain name, never «Ergänzung 1: …»
        assert "jobAdditionNumber" in payload, fact  # one payload shape per entity (ADR-202)
        assert payload["jobAdditionNumber"] == addition_number, fact


def test_a_release_with_no_job_names_no_number(db_session):
    """An order's cancellation or no-show releases bookings of no single job: neither key names one."""

    dealership = _make_dealership(db_session)
    order = db_session.get(
        ServiceOrder, insert_order(db_session, tenant_id=dealership.id, contact_id=uuid.uuid4(), vehicle_id=uuid.uuid4())
    )
    row = ServiceOrderBookingRelease(
        tenant_id=dealership.id, service_order_id=order.id, job_id=None, booking_id=uuid.uuid4(),
        cause=ReleaseCause.ORDER_CANCELLED, requested_at=utcnow(), requested_by=None, attempts=0,
    )
    db_session.add(row)
    db_session.flush()
    booking_releases._publish_decided(
        db_session, order=order, cause=ReleaseCause.ORDER_CANCELLED, actor_id=None, job_id=None, rows=[row]
    )
    db_session.commit()
    message = db_session.scalars(
        select(OutboxMessage).where(OutboxMessage.event_type == booking_releases.DECIDED_EVENT)
    ).one()
    assert (message.payload["jobName"], message.payload["jobAdditionNumber"]) == (None, None)


def test_the_notifications_carry_the_number_for_the_reader_to_word(db_session):
    dealership = _make_dealership(db_session)
    stopped_to, done_to, released_to = (technician(db_session, dealership.id, name=n) for n in ("Tom", "Ana", "Sandra"))

    handle_service_order_job_stopped_message(
        db_session, make_stopped_fact(db_session, dealership.id, [stopped_to.id], addition_number=2)
    )
    handle_service_order_position_done_message(
        db_session,
        make_position_done_fact(db_session, dealership.id, done_by=uuid.uuid4(), people=[done_to.id], addition_number=2),
    )
    handle_service_order_booking_release_decided_message(
        db_session,
        make_released_fact(db_session, dealership.id, advisor_id=released_to.id, decided_by=uuid.uuid4(), addition_number=2),
    )
    db_session.commit()

    for person in (stopped_to, done_to, released_to):
        params = _told(db_session, person.id).params
        # The plain name and n, each as stated: the SPA words «Ergänzung 2: Bremsen vorne» in his language.
        assert (params["jobName"], params["jobAdditionNumber"]) == ("Bremsen vorne", 2)


def test_a_job_that_is_no_addition_is_told_as_before(db_session):
    dealership = _make_dealership(db_session)
    tom = technician(db_session, dealership.id)

    handle_service_order_job_stopped_message(db_session, make_stopped_fact(db_session, dealership.id, [tom.id]))
    db_session.commit()

    assert "jobAdditionNumber" not in _told(db_session, tom.id).params


def test_a_fact_stated_before_the_key_existed_is_told_as_before(db_session):
    """A pending outbox row written before KAN-1121 has no `jobAdditionNumber`: the consumer reads it
    as it did, and the notification names the plain job."""

    dealership = _make_dealership(db_session)
    tom = technician(db_session, dealership.id)
    message = make_stopped_fact(db_session, dealership.id, [tom.id], addition_number=1)
    message.payload = {key: value for key, value in message.payload.items() if key != "jobAdditionNumber"}
    db_session.commit()

    handle_service_order_job_stopped_message(db_session, message)
    db_session.commit()

    params = _told(db_session, tom.id).params
    assert params == {"orderNumber": message.payload["orderNumber"], "jobName": "Bremsen vorne"}
