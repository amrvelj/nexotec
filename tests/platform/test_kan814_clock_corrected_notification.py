"""KAN-814 part 3b (decision 81: «the person is told», ADR-172): when somebody else —
the desk — corrects a technician's clock, he is told through platform's staff
notification. Aftersales states `aftersales.service_order_clock.corrected` in the
correction's own transaction (`clock_corrections._publish_corrected`, the real
producer) on every correction; platform's consumer raises
`assignment.workshop_clock_corrected` for the clock's person unless he corrected it
himself, linking to the order. Aftersales never calls `notify`."""

import uuid

from sqlalchemy import select

from app.core.outbox_model import OutboxMessage
from app.platform.consumers import handle_service_order_clock_corrected_message
from app.platform.identity.models.notification import Notification
from app.platform.identity.models.user import UserStatus
from tests.inventory.test_inventory_invoicing_gate import _make_dealership
from tests.workshop_job_stopped_support import make_clock_corrected_fact, technician


def _rows(db_session, order_id) -> list[Notification]:
    return list(db_session.scalars(select(Notification).where(Notification.subject_id == order_id)))


def test_the_person_is_told_when_the_desk_corrects_his_clock(db_session):
    dealership = _make_dealership(db_session)
    lea, desk = technician(db_session, dealership.id, name="Lea"), technician(db_session, dealership.id, name="Sandra")
    message = make_clock_corrected_fact(db_session, dealership.id, person=lea.id, corrected_by=desk.id)
    order_id = uuid.UUID(message.payload["serviceOrderId"])

    handle_service_order_clock_corrected_message(db_session, message)
    db_session.commit()

    (row,) = _rows(db_session, order_id)
    assert row.user_id == lea.id and row.event_code == "assignment.workshop_clock_corrected"
    assert row.dealership_id == dealership.id and row.link == f"/workshop/jobs/{message.payload['jobId']}"  # KAN-814 part 4b: the phone's job screen
    assert row.params == {
        "orderNumber": message.payload["orderNumber"],
        "positionText": "Bremsbeläge vorne",
        "correctedBy": "Sandra Empfang",
    }
    assert row.delivered_at is not None  # immediate by default


def test_his_own_correction_tells_nobody(db_session):
    dealership = _make_dealership(db_session)
    lea = technician(db_session, dealership.id, name="Lea")
    message = make_clock_corrected_fact(db_session, dealership.id, person=lea.id, corrected_by=lea.id, by_desk=False)

    handle_service_order_clock_corrected_message(db_session, message)
    db_session.commit()

    assert _rows(db_session, uuid.UUID(message.payload["serviceOrderId"])) == []


def test_a_person_no_longer_working_here_is_not_told(db_session):
    dealership = _make_dealership(db_session)
    gone = technician(db_session, dealership.id, status=UserStatus.DEACTIVATED, name="Gone")
    message = make_clock_corrected_fact(db_session, dealership.id, person=gone.id, corrected_by=uuid.uuid4())

    handle_service_order_clock_corrected_message(db_session, message)
    db_session.commit()

    assert _rows(db_session, uuid.UUID(message.payload["serviceOrderId"])) == []


def test_long_texts_are_cut_to_the_parameter_bound(db_session):
    dealership = _make_dealership(db_session)
    lea = technician(db_session, dealership.id, name="Lea")
    message = make_clock_corrected_fact(db_session, dealership.id, person=lea.id, corrected_by=uuid.uuid4(),
                                        position_text="x" * 200, corrected_by_label="y" * 200)

    handle_service_order_clock_corrected_message(db_session, message)
    db_session.commit()

    (row,) = _rows(db_session, uuid.UUID(message.payload["serviceOrderId"]))
    assert len(row.params["positionText"]) == 64 and len(row.params["correctedBy"]) == 64


def test_the_fact_names_the_correction(db_session):
    dealership = _make_dealership(db_session)
    lea = technician(db_session, dealership.id, name="Lea")
    message = make_clock_corrected_fact(db_session, dealership.id, person=lea.id, corrected_by=uuid.uuid4())

    assert message.aggregate_type == "service_order_clock"
    assert set(message.payload) >= {
        "correctionId", "clockId", "serviceOrderId", "orderNumber", "jobId", "jobName", "positionId", "positionText",
        "person", "byDesk",
        "correctedBy", "correctedByLabel", "oldStartedAt", "oldStoppedAt", "newStartedAt", "newStoppedAt",
    }
    assert db_session.scalar(select(OutboxMessage.id).where(OutboxMessage.id == message.id)) is not None
