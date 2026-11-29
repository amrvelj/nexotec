"""KAN-866: the workshop order's responsible advisor, told by a staff
notification when a decline, a delete or a stop releases planner bookings.

- The advisor is a user who acts in the Betrieb, by the three-column pattern:
  the creator by default, changed on the order (If-Match, open orders only),
  shown in the read and as D1's optional column; the name follows a rename
  overnight, and a leaver's open orders follow the platform's hand-over
  (D-A-35), as Sales' responsible seller does.
- A release of bookings by a decline, a delete or a stop states the fact
  `aftersales.service_order_booking_release.decided` (the real producer here);
  platform's consumer tells the advisor — never about their own change, never
  for a cancellation, never an advisor who has left.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select, update

from app.aftersales.models.order_planning import ReleaseCause, ServiceOrderBookingRelease
from app.aftersales.models.service_order import ServiceOrder
from app.aftersales.services import booking_releases
from app.aftersales.services.order_references import refresh_order_labels
from app.core.outbox_model import OutboxMessage
from app.platform.consumers import handle_service_order_booking_release_decided_message
from app.platform.identity.models.notification import Notification
from app.platform.identity.models.user import User, UserStatus
from tests.aftersales.planner_support import Planner, make_planner
from tests.aftersales.service_order_support import (
    Betrieb,
    add_job,
    add_position,
    create_order,
    headers,
    labour_by_time,
    make_betrieb,
    make_contact,
    make_vehicle,
    new_order,
)
from tests.aftersales.test_kan812_order_in_planner import _book, _ok, at
from tests.bookings_released_support import make_released_fact
from tests.identity_support import create_user, deactivate
from tests.inventory.test_inventory_invoicing_gate import _make_dealership
from tests.workshop_job_stopped_support import technician


@pytest.fixture()
def betrieb(client, db_session) -> Betrieb:
    return make_betrieb(client, db_session)


@pytest.fixture()
def planner(client, db_session, betrieb) -> Planner:
    return make_planner(client, db_session, betrieb)


def _colleague(client, betrieb: Betrieb, first: str = "Marco", last: str = "Annahme") -> uuid.UUID:
    user = create_user(client, str(betrieb.id), firstName=first, lastName=last, role="service_advisor",
                       accessRoles=["aftersales"], isDealerManager=False)
    return uuid.UUID(user["id"])


def _patch(client, betrieb: Betrieb, order: dict, advisor: uuid.UUID | None, *, user_id: uuid.UUID | None = None):
    return client.patch(
        f"/v1/service-orders/{order['id']}",
        json={"advisorUserId": str(advisor) if advisor else None},
        headers=headers(betrieb, if_match=order["version"], user_id=user_id),
    )


def _reason(response) -> str:
    return response.json()["error"]["details"]["reason"]


def _told(db_session, user_id: uuid.UUID) -> list[Notification]:
    return list(db_session.scalars(select(Notification).where(Notification.user_id == user_id)))


def _deliver_decided(db_session, order_id: str) -> list[OutboxMessage]:
    """Platform's consumer, run on every release fact of the order (the worker's job)."""

    messages = [
        message
        for message in db_session.scalars(
            select(OutboxMessage).where(OutboxMessage.event_type == booking_releases.DECIDED_EVENT)
        )
        if message.payload["serviceOrderId"] == order_id
    ]
    for message in messages:
        # The envelope names a release decision of the change by its own id (ADR-202, ADR-239).
        assert message.aggregate_type == "service_order_booking_release"
        assert str(message.aggregate_id) in message.payload["releaseIds"]
        decision = db_session.get(ServiceOrderBookingRelease, message.aggregate_id)
        assert decision is not None and str(decision.service_order_id) == order_id
    for message in messages:
        handle_service_order_booking_release_decided_message(db_session, message)
    db_session.commit()
    return messages


# --- criterion 1: the default, the change, the read ------------------------------------------------


def test_the_creator_is_the_advisor_by_default(client, db_session, betrieb):
    order = new_order(client, db_session, betrieb)

    assert (order["advisorUserId"], order["advisorLabel"]) == (str(betrieb.user_id), "Sandra Kundendienst")
    row = db_session.get(ServiceOrder, uuid.UUID(order["id"]))
    assert row.created_by == betrieb.user_id and row.advisor_label_refreshed_at is not None
    listed = client.get("/v1/service-orders", headers=headers(betrieb)).json()["items"]
    assert [(item["advisorUserId"], item["advisorLabel"]) for item in listed] == [
        (str(betrieb.user_id), "Sandra Kundendienst")
    ]


def test_a_creator_who_does_not_act_in_the_betrieb_leaves_the_order_without_one(client, db_session, betrieb):
    response = client.post(
        "/v1/service-orders",
        json={"locationId": str(betrieb.location_id), "contactId": str(make_contact(db_session, betrieb).id),
              "vehicleId": str(make_vehicle(db_session))},
        headers=headers(betrieb, user_id=uuid.uuid4()),
    )

    assert response.status_code == 201, response.text
    assert (response.json()["advisorUserId"], response.json()["advisorLabel"]) == (None, None)


def test_the_advisor_is_changed_on_the_order_with_if_match_and_shows_in_the_history(client, db_session, betrieb):
    marco = _colleague(client, betrieb)
    order = new_order(client, db_session, betrieb)

    changed = _patch(client, betrieb, order, marco)

    assert changed.status_code == 200, changed.text
    body = changed.json()
    assert (body["advisorUserId"], body["advisorLabel"], body["version"]) == (
        str(marco), "Marco Annahme", order["version"] + 1,
    )
    stale = _patch(client, betrieb, order, betrieb.user_id)
    assert stale.status_code == 409, "the old version is refused"
    history = client.get(f"/v1/service-orders/{order['id']}/history", headers=headers(betrieb)).json()["items"]
    entry = next(e for e in history if e["action"] == "service_order_parties_changed")
    assert (entry["before"]["advisorLabel"], entry["after"]["advisorLabel"]) == ("Sandra Kundendienst", "Marco Annahme")

    cleared = _patch(client, betrieb, body, None)
    assert cleared.status_code == 200, cleared.text
    assert (cleared.json()["advisorUserId"], cleared.json()["advisorLabel"]) == (None, None)


def test_someone_who_does_not_act_in_the_betrieb_is_refused(client, db_session, betrieb):
    other = make_betrieb(client, db_session)
    order = new_order(client, db_session, betrieb)

    response = _patch(client, betrieb, order, other.user_id)

    assert response.status_code == 422, response.text
    assert _reason(response) == "service_order_advisor_not_acting"
    assert db_session.get(ServiceOrder, uuid.UUID(order["id"])).advisor_user_id == betrieb.user_id


def test_a_frozen_order_keeps_its_advisor(client, db_session, betrieb):
    marco = _colleague(client, betrieb)
    order = new_order(client, db_session, betrieb)
    cancelled = client.post(
        f"/v1/service-orders/{order['id']}/cancel", json={"reason": "Kunde verzichtet"},
        headers=headers(betrieb, if_match=order["version"]),
    )
    assert cancelled.status_code == 200, cancelled.text

    response = _patch(client, betrieb, cancelled.json(), marco)

    assert response.status_code == 409 and _reason(response) == "service_order_frozen"


def test_d1_shows_the_advisor_as_a_column_and_the_chip_lists_open_orders_without_one(client, db_session, betrieb):
    marco = _colleague(client, betrieb)
    mine = new_order(client, db_session, betrieb)
    marcos = _ok(_patch(client, betrieb, new_order(client, db_session, betrieb), marco))
    nobody = _ok(_patch(client, betrieb, new_order(client, db_session, betrieb), None))
    schema = client.get("/v1/service-orders/grid-schema", headers=headers(betrieb)).json()["fields"]
    advisor = next(f for f in schema if f["field"] == "advisorLabel")
    assert advisor["sortable"] and not advisor["defaultVisible"], "an optional column of D1"

    filtered = client.get(
        "/v1/service-orders", params={"filter": "advisorLabel:equals:Marco Annahme"}, headers=headers(betrieb)
    ).json()["items"]
    unassigned = client.get("/v1/service-orders", params={"chip": "unassigned"}, headers=headers(betrieb)).json()["items"]
    by_advisor = client.get("/v1/service-orders", params={"sort": "advisorLabel:asc"}, headers=headers(betrieb))

    assert [item["id"] for item in filtered] == [marcos["id"]]
    assert [item["id"] for item in unassigned] == [nobody["id"]]
    assert by_advisor.status_code == 200
    assert {item["id"] for item in by_advisor.json()["items"]} == {mine["id"], marcos["id"], nobody["id"]}


def test_the_advisors_name_follows_a_rename_overnight_and_a_leavers_is_kept(client, db_session, betrieb):
    marco = _colleague(client, betrieb)
    sandras = new_order(client, db_session, betrieb)
    marcos = _ok(_patch(client, betrieb, new_order(client, db_session, betrieb), marco))
    db_session.execute(update(User).where(User.id == betrieb.user_id).values(last_name="Werkstatt"))
    db_session.execute(update(User).where(User.id == marco).values(last_name="Weg", status=UserStatus.DEACTIVATED))
    db_session.commit()

    report = refresh_order_labels(db_session)

    db_session.expire_all()
    renamed = db_session.get(ServiceOrder, uuid.UUID(sandras["id"]))
    kept = db_session.get(ServiceOrder, uuid.UUID(marcos["id"]))
    assert renamed.advisor_label == "Sandra Werkstatt"
    assert renamed.version == sandras["version"], "a copy refreshed on purpose moves no version"
    assert kept.advisor_label == "Marco Annahme", "a deactivated user's name is kept"
    assert (renamed.id, "advisor_label", "Sandra Kundendienst", "Sandra Werkstatt") in report.changed


# --- criterion 2: the advisor is told ---------------------------------------------------------------


def _booked_job(client, db_session, betrieb, planner: Planner) -> tuple[dict, dict]:
    order = add_job(client, betrieb, new_order(client, db_session, betrieb), "Bremsen vorne")
    job = order["jobs"][0]
    order = _ok(_book(client, betrieb, order, job["id"], planner.lift_1, [planner.lea], at(1, 8), at(1, 10)), 201)
    return order, job


def test_a_decline_by_a_colleague_tells_the_advisor_once_with_a_link(client, db_session, betrieb, planner):
    marco = _colleague(client, betrieb)
    order, job = _booked_job(client, db_session, betrieb, planner)

    answered = client.post(
        f"/v1/service-orders/{order['id']}/answers",
        json={"channel": "phone", "jobs": [{"jobId": job["id"], "result": "declined", "note": "Macht es selbst"}]},
        headers=headers(betrieb, if_match=order["version"], user_id=marco),
    )
    assert answered.status_code == 201, answered.text
    (message,) = _deliver_decided(db_session, order["id"])

    assert message.payload["cause"] == "job_declined" and message.payload["decidedBy"] == str(marco)
    assert message.payload["advisorUserId"] == str(betrieb.user_id) and message.payload["jobName"] == "Bremsen vorne"
    (notice,) = _told(db_session, betrieb.user_id)
    assert notice.event_code == "assignment.workshop_bookings_released"
    assert notice.link == f"/aftersales/orders/{order['id']}" and notice.dealership_id == betrieb.id
    assert notice.params == {
        "orderNumber": order["orderNumber"], "jobName": "Bremsen vorne", "cause": "job_declined", "count": 1,
    }
    assert _told(db_session, marco) == [], "who made the change is not told"


def test_two_groups_declined_in_one_answer_tell_the_advisor_once_per_group(client, db_session, betrieb, planner):
    marco = _colleague(client, betrieb)
    order, first = _booked_job(client, db_session, betrieb, planner)
    order = add_job(client, betrieb, order, "Reifenwechsel")
    second = next(job for job in order["jobs"] if job["name"] == "Reifenwechsel")
    order = _ok(_book(client, betrieb, order, second["id"], planner.lift_1, [planner.max], at(1, 11), at(1, 13)), 201)

    answered = client.post(
        f"/v1/service-orders/{order['id']}/answers",
        json={"channel": "phone", "jobs": [
            {"jobId": first["id"], "result": "declined", "note": "Macht es selbst"},
            {"jobId": second["id"], "result": "declined", "note": "Nächstes Mal"},
        ]},
        headers=headers(betrieb, if_match=order["version"], user_id=marco),
    )
    assert answered.status_code == 201, answered.text
    _deliver_decided(db_session, order["id"])

    # Each group's release is its own decision: one notice per group, each naming it.
    assert sorted(n.params["jobName"] for n in _told(db_session, betrieb.user_id)) == ["Bremsen vorne", "Reifenwechsel"]


def test_a_delete_by_a_colleague_tells_the_advisor(client, db_session, betrieb, planner):
    marco = _colleague(client, betrieb)
    order, job = _booked_job(client, db_session, betrieb, planner)

    deleted = client.delete(
        f"/v1/service-orders/{order['id']}/jobs/{job['id']}",
        headers=headers(betrieb, if_match=order["version"], user_id=marco),
    )
    assert deleted.status_code == 200, deleted.text
    _deliver_decided(db_session, order["id"])

    (notice,) = _told(db_session, betrieb.user_id)
    assert notice.params["cause"] == "job_deleted"


def test_a_stop_of_a_clocked_group_by_a_colleague_tells_the_advisor(client, db_session, betrieb, planner):
    """End to end since KAN-814's clock: the technician clocks on, the customer declines at the
    desk without billing the hours, the group stops (ruling 48) and its work ahead is released."""

    from app.core.auth import AccessRole

    marco = _colleague(client, betrieb)
    tom = uuid.UUID(create_user(client, str(betrieb.id), firstName="Tom", lastName="Technik", role="technician",
                                accessRoles=["technician"], isDealerManager=False)["id"])
    order, job = _booked_job(client, db_session, betrieb, planner)
    order = _ok(add_position(client, betrieb, order, job["id"], **labour_by_time(betrieb, "1.5", text="Bremsen")), 201)
    order = _ok(client.post(f"/v1/service-orders/{order['id']}/answers",
                            json={"channel": "desk", "jobs": [{"jobId": job["id"], "result": "accepted"}]},
                            headers=headers(betrieb, if_match=order["version"])), 201)
    order = _ok(client.post(f"/v1/service-orders/{order['id']}/arrival", json={"mileage": 42_000},
                            headers=headers(betrieb, if_match=order["version"])), 201)
    position = next(p for p in order["jobs"][0]["positions"] if p["kind"] == "labour_time")
    _ok(client.post(f"/v1/technician/positions/{position['id']}/clock", json={},
                    headers=headers(betrieb, AccessRole.TECHNICIAN, user_id=tom)), 201)
    order = _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))

    stopped = client.post(
        f"/v1/service-orders/{order['id']}/answers",
        json={"channel": "phone", "jobs": [
            {"jobId": job["id"], "result": "declined", "note": "Doch nicht", "hoursBilled": False},
        ]},
        headers=headers(betrieb, if_match=order["version"], user_id=marco),
    )
    assert stopped.status_code == 201, stopped.text
    assert stopped.json()["jobs"][0]["stopped"]
    _deliver_decided(db_session, order["id"])

    (notice,) = _told(db_session, betrieb.user_id)
    assert (notice.params["cause"], notice.params["count"]) == ("job_stopped", 1)


def test_the_advisor_is_not_told_about_their_own_change(client, db_session, betrieb, planner):
    order, job = _booked_job(client, db_session, betrieb, planner)

    answered = client.post(
        f"/v1/service-orders/{order['id']}/answers",
        json={"channel": "phone", "jobs": [{"jobId": job["id"], "result": "declined", "note": "Macht es selbst"}]},
        headers=headers(betrieb, if_match=order["version"]),
    )
    assert answered.status_code == 201, answered.text
    messages = _deliver_decided(db_session, order["id"])

    assert len(messages) == 1, "the fact is stated all the same"
    assert _told(db_session, betrieb.user_id) == []


def test_a_cancellation_releases_but_does_not_tell_the_advisor(client, db_session, betrieb, planner):
    marco = _colleague(client, betrieb)
    order, _ = _booked_job(client, db_session, betrieb, planner)

    cancelled = client.post(
        f"/v1/service-orders/{order['id']}/cancel", json={"reason": "Kunde verzichtet"},
        headers=headers(betrieb, if_match=order["version"], user_id=marco),
    )
    assert cancelled.status_code == 200, cancelled.text
    (message,) = _deliver_decided(db_session, order["id"])

    assert message.payload["cause"] == "order_cancelled"
    assert _told(db_session, betrieb.user_id) == []


@pytest.mark.parametrize("cause", [ReleaseCause.JOB_DECLINED, ReleaseCause.JOB_DELETED, ReleaseCause.JOB_STOPPED])
def test_each_cause_the_advisor_is_told_of_carries_its_code(db_session, cause):
    dealership = _make_dealership(db_session)
    sandra = technician(db_session, dealership.id, name="Sandra")
    message = make_released_fact(db_session, dealership.id, advisor_id=sandra.id, decided_by=uuid.uuid4(), cause=cause)

    handle_service_order_booking_release_decided_message(db_session, message)
    db_session.commit()

    (notice,) = _told(db_session, sandra.id)
    assert (notice.params["cause"], notice.params["count"]) == (cause.value, 2)


def test_an_advisor_who_left_or_an_order_without_one_tells_nobody(db_session):
    dealership = _make_dealership(db_session)
    left = technician(db_session, dealership.id, name="Gone", status=UserStatus.DEACTIVATED)
    messages = [
        make_released_fact(db_session, dealership.id, advisor_id=left.id, decided_by=uuid.uuid4()),
        make_released_fact(db_session, dealership.id, advisor_id=None, decided_by=uuid.uuid4()),
    ]

    for message in messages:
        handle_service_order_booking_release_decided_message(db_session, message)
    db_session.commit()

    assert db_session.scalars(select(Notification)).all() == []


# --- criterion 1: a leaver's orders follow the platform's hand-over --------------------------------


def _ownership(client, betrieb: Betrieb, user_id: uuid.UUID) -> list[dict]:
    from tests.identity_support import platform_admin_headers

    response = client.get(f"/v1/dealerships/{betrieb.id}/users/{user_id}/ownership", headers=platform_admin_headers())
    assert response.status_code == 200, response.text
    return response.json()["groups"]


def test_a_leavers_open_orders_go_to_the_colleague_and_frozen_ones_keep_their_advisor(client, db_session, betrieb):
    heir = _colleague(client, betrieb, "Nina", "Nachfolge")
    # The platform hands over only to an active colleague (D-A-35), never an invited one.
    db_session.execute(update(User).where(User.id == heir).values(status=UserStatus.ACTIVE))
    db_session.commit()
    open_1, open_2 = new_order(client, db_session, betrieb), new_order(client, db_session, betrieb)
    frozen = new_order(client, db_session, betrieb)
    client.post(
        f"/v1/service-orders/{frozen['id']}/cancel", json={"reason": "Kunde verzichtet"},
        headers=headers(betrieb, if_match=frozen["version"]),
    )
    assert _ownership(client, betrieb, betrieb.user_id) == [{"module": "aftersales", "group": "orders", "count": 2}]

    response = deactivate(
        client, str(betrieb.id), {"id": str(betrieb.user_id)},
        transfers=[{"module": "aftersales", "group": "orders", "toUserId": str(heir)}],
    )

    assert response.status_code == 200, response.text
    db_session.expire_all()
    for order in (open_1, open_2):
        row = db_session.get(ServiceOrder, uuid.UUID(order["id"]))
        assert (row.advisor_user_id, row.advisor_label) == (heir, "Nina Nachfolge")
        assert row.version == order["version"] + 1, "an open screen then saves as stale"
    history = client.get(
        f"/v1/service-orders/{open_1['id']}/history", headers=headers(betrieb, user_id=heir)
    ).json()["items"]
    handover = next(e for e in history if e["action"] == "service_order_advisor_handover")
    assert (handover["after"]["advisorLabel"], handover["reason"]) == ("Nina Nachfolge", "test")
    kept = db_session.get(ServiceOrder, uuid.UUID(frozen["id"]))
    assert kept.advisor_user_id == betrieb.user_id
    assert _ownership(client, betrieb, betrieb.user_id) == []


def test_a_leavers_orders_handed_to_nobody_wait_in_the_unassigned_chip(client, db_session, betrieb):
    order = new_order(client, db_session, betrieb)
    stays = _colleague(client, betrieb)

    response = deactivate(
        client, str(betrieb.id), {"id": str(betrieb.user_id)},
        transfers=[{"module": "aftersales", "group": "orders", "toUserId": None}],
    )

    assert response.status_code == 200, response.text
    unassigned = client.get(
        "/v1/service-orders", params={"chip": "unassigned"}, headers=headers(betrieb, user_id=stays)
    ).json()["items"]
    assert [(item["id"], item["advisorUserId"]) for item in unassigned] == [(order["id"], None)]


def test_a_colleague_who_cannot_act_where_the_orders_are_is_refused_as_a_whole(client, db_session, betrieb):
    other = make_betrieb(client, db_session)
    order = new_order(client, db_session, betrieb)

    response = deactivate(
        client, str(betrieb.id), {"id": str(betrieb.user_id)},
        transfers=[{"module": "aftersales", "group": "orders", "toUserId": str(other.user_id)}],
    )

    assert response.status_code == 422, response.text
    assert db_session.get(ServiceOrder, uuid.UUID(order["id"])).advisor_user_id == betrieb.user_id


def test_creating_an_order_by_api_still_needs_no_advisor_field(client, db_session, betrieb):
    """No new required request field (a breaking contract change, CLAUDE.md)."""

    response = create_order(client, betrieb, make_contact(db_session, betrieb).id, make_vehicle(db_session))
    assert response.status_code == 201, response.text
