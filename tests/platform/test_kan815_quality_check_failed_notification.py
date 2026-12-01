"""KAN-815 (decision 58: «the people who worked on it see the note», ADR-172): when a
quality check fails, everyone who clocked on the order is told, with the note, through
platform's staff notification. Aftersales states
`aftersales.service_order_quality_check.failed` in the check's own transaction
(`quality_checks._publish_failed`, the real producer); platform's consumer raises
`assignment.workshop_quality_check_failed` for each person who still works in the
Betrieb, linking to the job he clocked on, on his phone. Aftersales never calls `notify`."""

import uuid

from sqlalchemy import select

from app.platform.consumers import handle_quality_check_failed_message
from app.platform.identity.models.notification import Notification
from app.platform.identity.models.user import UserStatus
from tests.inventory.test_inventory_invoicing_gate import _make_dealership
from tests.workshop_job_stopped_support import make_quality_check_failed_fact, technician


def _rows(db_session, order_id) -> list[Notification]:
    return list(
        db_session.scalars(
            select(Notification).where(Notification.subject_id == order_id).order_by(Notification.created_at)
        )
    )


def test_everyone_who_clocked_is_told_with_the_note(db_session):
    dealership = _make_dealership(db_session)
    lea, tom = technician(db_session, dealership.id, name="Lea"), technician(db_session, dealership.id, name="Tom")
    message = make_quality_check_failed_fact(db_session, dealership.id, people=[lea.id, tom.id],
                                             checked_by=uuid.uuid4())
    order_id = uuid.UUID(message.payload["serviceOrderId"])

    handle_quality_check_failed_message(db_session, message)
    db_session.commit()

    rows = _rows(db_session, order_id)
    assert {row.user_id for row in rows} == {lea.id, tom.id}
    for row in rows:
        assert row.event_code == "assignment.workshop_quality_check_failed"
        # KAN-814 part 4b: the job he clocked on, on his phone (a technician cannot open the desk page).
        assert row.dealership_id == dealership.id
        assert row.link == f"/workshop/jobs/{message.payload['jobs'][str(row.user_id)]}"
        assert row.params == {
            "orderNumber": message.payload["orderNumber"],
            "note": "Bremsflüssigkeit nicht entlüftet",
            "checkedBy": "Sandra Empfang",
        }
        assert row.delivered_at is not None  # immediate by default


def test_a_long_note_is_cut_to_the_parameter_bound(db_session):
    dealership = _make_dealership(db_session)
    lea = technician(db_session, dealership.id, name="Lea")
    message = make_quality_check_failed_fact(db_session, dealership.id, people=[lea.id], checked_by=uuid.uuid4(),
                                             note="x" * 400)

    handle_quality_check_failed_message(db_session, message)
    db_session.commit()

    (row,) = _rows(db_session, uuid.UUID(message.payload["serviceOrderId"]))
    assert row.params["note"] == "x" * 63 + "…"  # marked as cut


def test_a_person_no_longer_working_here_is_not_told(db_session):
    dealership = _make_dealership(db_session)
    gone = technician(db_session, dealership.id, status=UserStatus.DEACTIVATED, name="Gone")
    message = make_quality_check_failed_fact(db_session, dealership.id, people=[gone.id], checked_by=uuid.uuid4())

    handle_quality_check_failed_message(db_session, message)
    db_session.commit()

    assert _rows(db_session, uuid.UUID(message.payload["serviceOrderId"])) == []
