"""KAN-814 part 2a (decision 56, criterion 5, ADR-172): when a technician marks a
position done while a colleague's clock runs on it, the colleague's clock ends
and he is told, through platform's staff notification.

Aftersales states `aftersales.service_order_position.done` in the «done»'s own
transaction (`clocks._publish_done`, the real producer) on every «done», naming
everyone whose running clock it ended; platform's consumer raises
`assignment.workshop_position_done` for each of them except the one who marked
it, linking to the order. Aftersales never calls `notify`.
"""

import uuid

from sqlalchemy import select

from app.aftersales.services import clocks
from app.core.outbox_model import OutboxMessage
from app.platform.consumers import handle_service_order_position_done_message
from app.platform.identity.models.notification import (
    Notification,
    NotificationFamily,
    NotificationTiming,
    UserNotificationPreference,
)
from app.platform.identity.models.user import UserStatus
from app.platform.identity.services import notification_catalogue
from app.platform.identity.services.notification_catalogue import NotificationEventCode
from tests.inventory.test_inventory_invoicing_gate import _make_dealership
from tests.workshop_job_stopped_support import make_position_done_fact, technician


def _rows(db_session, order_id) -> list[Notification]:
    return list(db_session.scalars(select(Notification).where(Notification.subject_id == order_id)))


def test_each_colleague_whose_clock_ended_is_told_once_and_the_one_who_marked_it_is_not(db_session):
    dealership = _make_dealership(db_session)
    marco, lea, ana = (technician(db_session, dealership.id, name=n) for n in ("Marco", "Lea", "Ana"))
    technician(db_session, dealership.id, name="Not clocked")
    message = make_position_done_fact(db_session, dealership.id, done_by=marco.id, people=[marco.id, lea.id, ana.id])
    order_id = uuid.UUID(message.payload["serviceOrderId"])

    handle_service_order_position_done_message(db_session, message)
    db_session.commit()

    rows = _rows(db_session, order_id)
    assert sorted(r.user_id for r in rows) == sorted([lea.id, ana.id])
    for row in rows:
        assert row.event_code == "assignment.workshop_position_done"
        assert row.dealership_id == dealership.id
        assert row.subject_type == "service_order"
        assert row.link == f"/workshop/jobs/{message.payload['jobId']}"  # KAN-814 part 4b: the phone's job screen
        assert row.params == {
            "orderNumber": message.payload["orderNumber"],
            "jobName": "Bremsen vorne",
            "positionText": "Bremsbeläge vorne",
        }
        assert row.delivered_at is not None  # immediate by default


def test_his_own_clock_alone_tells_nobody(db_session):
    dealership = _make_dealership(db_session)
    marco = technician(db_session, dealership.id, name="Marco")
    message = make_position_done_fact(db_session, dealership.id, done_by=marco.id, people=[marco.id])

    handle_service_order_position_done_message(db_session, message)
    db_session.commit()

    assert _rows(db_session, uuid.UUID(message.payload["serviceOrderId"])) == []


def test_nobody_outside_the_betrieb_and_no_deactivated_user_is_told(db_session):
    dealership, other = _make_dealership(db_session), _make_dealership(db_session)
    marco, lea = technician(db_session, dealership.id, name="Marco"), technician(db_session, dealership.id, name="Lea")
    gone = technician(db_session, dealership.id, status=UserStatus.DEACTIVATED, name="Gone")
    stranger = technician(db_session, other.id, name="Stranger")
    message = make_position_done_fact(
        db_session, dealership.id, done_by=marco.id, people=[lea.id, gone.id, stranger.id]
    )

    handle_service_order_position_done_message(db_session, message)
    db_session.commit()

    assert [r.user_id for r in _rows(db_session, uuid.UUID(message.payload["serviceOrderId"]))] == [lea.id]


def test_a_colleague_who_switched_the_assignment_family_off_gets_nothing(db_session):
    dealership = _make_dealership(db_session)
    marco, lea = technician(db_session, dealership.id, name="Marco"), technician(db_session, dealership.id, name="Lea")
    db_session.add(
        UserNotificationPreference(
            user_id=lea.id, family=NotificationFamily.ASSIGNMENT, timing=NotificationTiming.OFF, in_app=True, push=True
        )
    )
    db_session.commit()
    message = make_position_done_fact(db_session, dealership.id, done_by=marco.id, people=[lea.id])

    handle_service_order_position_done_message(db_session, message)
    db_session.commit()

    assert _rows(db_session, uuid.UUID(message.payload["serviceOrderId"])) == []


def test_long_texts_are_cut_to_the_parameter_bound(db_session):
    dealership = _make_dealership(db_session)
    marco, lea = technician(db_session, dealership.id, name="Marco"), technician(db_session, dealership.id, name="Lea")
    message = make_position_done_fact(
        db_session, dealership.id, done_by=marco.id, people=[lea.id], position_text="Ö" * 300
    )

    handle_service_order_position_done_message(db_session, message)
    db_session.commit()

    (row,) = _rows(db_session, uuid.UUID(message.payload["serviceOrderId"]))
    assert row.params["positionText"] == "Ö" * 64


def test_the_code_is_an_assignment_familys_switchable_immediate_event():
    spec = notification_catalogue.BY_CODE[NotificationEventCode.WORKSHOP_POSITION_DONE.value]
    assert spec.family is NotificationFamily.ASSIGNMENT
    assert spec.default_timing is NotificationTiming.IMMEDIATE
    assert spec.switchable is True
    assert set(spec.push_title) == set(notification_catalogue.LANGUAGES)


# --- end to end: the real «done» route states the fact; a refused one states nothing -------------


def test_done_through_the_route_states_the_fact_naming_whose_clocks_ended(client, db_session):
    from tests.aftersales.service_order_support import make_betrieb
    from tests.aftersales.test_kan814_clock import _labour, _order, _start, _tech, _technician

    betrieb = make_betrieb(client, db_session)
    marco, lea = _technician(client, betrieb), _technician(client, betrieb, "Lea", "Meier")
    order = _order(client, db_session, betrieb)
    position = _labour(order)[0]["id"]
    assert _start(client, betrieb, lea, position).status_code == 201

    asked = client.post(f"/v1/technician/positions/{position}/done", json={},
                        headers=_tech(betrieb, marco, if_match=order["version"]))
    assert asked.status_code == 409
    facts = select(OutboxMessage).where(OutboxMessage.event_type == clocks.POSITION_DONE_EVENT)
    assert db_session.scalars(facts).all() == []  # the question writes nothing

    done = client.post(f"/v1/technician/positions/{position}/done", json={"confirmWhileClocked": True},
                       headers=_tech(betrieb, marco, if_match=order["version"]))
    assert done.status_code == 200, done.text
    (fact,) = db_session.scalars(facts).all()
    assert fact.aggregate_type == "service_order_position"
    assert fact.aggregate_id == uuid.UUID(position)
    assert fact.payload["people"] == [str(lea)]
    assert fact.payload["doneBy"] == str(marco)
    assert fact.payload["state"] == "done"

    handle_service_order_position_done_message(db_session, fact)
    db_session.commit()
    assert [r.user_id for r in _rows(db_session, uuid.UUID(order["id"]))] == [lea]
