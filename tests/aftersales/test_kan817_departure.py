"""KAN-817 (AS1-14): the car leaves — the handover (D12), «Fahrzeug geht: festhalten» on a
cancelled order, the Kreditsperre; the one gate of table 3.4 (decisions 77, 318; ruling 63).
Checks 38 (the handover part), 39, 40, 41, 42 (the handover part), and criteria 1-7.

The order of the slice is built through the API, as the desk builds it: a job with fixed-price
labour, the customer's yes, «Fahrzeug ist da», the technician's «done», «Rechnungsbereit».
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from sqlalchemy import select

from app.aftersales.models.service_stay import ServiceStay
from app.contact.models.contact import Contact
from app.core.audit_model import AuditEvent
from app.core.auth import AccessRole
from app.core.outbox_model import OutboxMessage
from app.core.relative_dates import today_in_session_zone
from app.vehicle.consumers import handle_stay_departed_message
from app.vehicle.models.vehicle_history import OdometerSource
from app.vehicle.public import current_mileage
from app.vehicle.services.vehicle_history import record_odometer_reading
from tests.aftersales.service_order_support import (
    add_job,
    add_position,
    create_order,
    headers,
    make_betrieb,
    make_contact,
    make_vehicle,
)
from tests.identity_support import create_user


@pytest.fixture()
def betrieb(client, db_session):
    return make_betrieb(client, db_session)


@pytest.fixture()
def tech(client, betrieb) -> uuid.UUID:
    user = create_user(client, str(betrieb.id), firstName="Marco", lastName="Mechaniker", role="technician",
                       accessRoles=["technician"], isDealerManager=False)
    return uuid.UUID(user["id"])


def _ok(response, status: int = 200) -> dict:
    assert response.status_code == status, response.text
    return response.json()


def _reason(response) -> str:
    return response.json()["error"]["details"]["reason"]


def _person(db, betrieb, *, first: str = "Nicola", last: str = "Croci", credit_block: bool = False) -> Contact:
    contact = Contact(
        group_id=betrieb.group_id, contact_number=f"K-{uuid.uuid4().hex[:10]}", contact_type="individual",
        first_name=first, last_name=last, language="de", credit_block=credit_block,
        credit_block_reason="Offene Posten" if credit_block else None,
    )
    db.add(contact)
    db.commit()
    return contact


def _read(client, betrieb, order_id: str) -> dict:
    return _ok(client.get(f"/v1/service-orders/{order_id}", headers=headers(betrieb)))


def _open_order(client, db, betrieb, *, contact: Contact | None = None, vehicle_id: uuid.UUID | None = None,
                **extra) -> dict:
    """An accepted order with one fixed-price labour position, not yet received."""

    contact = contact or _person(db, betrieb)
    order = _ok(create_order(client, betrieb, contact.id, vehicle_id or make_vehicle(db), **extra), 201)
    order = add_job(client, betrieb, order)
    job_id = order["jobs"][0]["id"]
    order = _ok(add_position(client, betrieb, order, job_id, kind="labour_fixed", text="Ölwechsel",
                             labourCategoryId=str(betrieb.category_id), unitPrice="120.00", priceEntered="net"), 201)
    return _ok(client.post(f"/v1/service-orders/{order['id']}/answers",
                           json={"channel": "desk", "jobs": [{"jobId": job_id, "result": "accepted"}]},
                           headers=headers(betrieb, if_match=order["version"])), 201)


def _arrive(client, betrieb, order: dict, mileage: int = 42_000) -> dict:
    return _ok(client.post(f"/v1/service-orders/{order['id']}/arrival", json={"mileage": mileage},
                           headers=headers(betrieb, if_match=order["version"])), 201)


def _work_done_and_ready(client, betrieb, tech, order_id: str) -> dict:
    order = _read(client, betrieb, order_id)
    position = order["jobs"][0]["positions"][0]["id"]
    _ok(client.post(f"/v1/technician/positions/{position}/done", json={},
                    headers=headers(betrieb, AccessRole.TECHNICIAN, user_id=tech, if_match=order["version"])))
    version = _read(client, betrieb, order_id)["version"]
    _ok(client.post(f"/v1/service-orders/{order_id}/ready-for-billing", json={},
                    headers=headers(betrieb, if_match=version)), 201)
    return _read(client, betrieb, order_id)


def _ready_here(client, db, betrieb, tech, **kwargs) -> dict:
    order = _arrive(client, betrieb, _open_order(client, db, betrieb, **kwargs))
    return _work_done_and_ready(client, betrieb, tech, order["id"])


def _hand_over(client, betrieb, order: dict, *, request_headers=None, **body):
    payload = {"takenBy": "contact", "keyHandedOver": True, "mileage": 42_100, **body}
    return client.post(f"/v1/service-orders/{order['id']}/handover", json=payload,
                       headers=request_headers or headers(betrieb, if_match=order["version"]))


def _cancel(client, betrieb, order: dict) -> dict:
    return _ok(client.post(f"/v1/service-orders/{order['id']}/cancel", json={"reason": "Kunde zieht zurück"},
                           headers=headers(betrieb, if_match=order["version"])))


def _festhalten(client, betrieb, order: dict, *, at: dt.datetime | None = None, name: str = "Chiara Lombardi",
                request_headers=None):
    at = at or dt.datetime.now(dt.UTC)
    return client.post(f"/v1/service-orders/{order['id']}/cancelled-departure",
                       json={"takenByName": name, "departedAt": at.isoformat()},
                       headers=request_headers or headers(betrieb, if_match=order["version"]))


def _stay(db, order: dict) -> ServiceStay:
    db.expire_all()
    stay = db.get(ServiceStay, uuid.UUID(order["stay"]["id"]))
    assert stay is not None
    return stay


# --- the handover (D12) ------------------------------------------------------------------------


def test_handover_lets_the_car_go_and_stores_the_record_as_shown(client, db_session, betrieb, tech):
    """Criteria 3 and 7: who took it, the key, the mileage; the order shows it handed over; the
    history names it; the record keeps what the dialog showed."""

    order = _ready_here(client, db_session, betrieb, tech)
    after = _ok(_hand_over(client, betrieb, order), 201)

    assert after["workshopStatus"] == "handed_over"
    stay = after["stay"]
    assert stay["departedAt"] is not None
    assert stay["departureKind"] == "handover"
    assert stay["takenByKind"] == "contact"
    assert stay["takenByName"] == "Nicola Croci"
    assert stay["keyHandedOver"] is True
    assert stay["departureMileage"] == 42_100
    assert stay["departedByLabel"] == "Sandra Kundendienst"
    record = _stay(db_session, after).departure_record
    assert record["takenBy"] == {"kind": "contact", "contactId": order["contact"]["contactId"], "name": "Nicola Croci"}
    assert [line["orderNumber"] for line in record["orders"]] == [order["orderNumber"]]
    assert record["orders"][0]["total"] == "129.70"
    assert record["mileage"] == 42_100 and record["keyHandedOver"] is True
    history = _ok(client.get(f"/v1/service-orders/{order['id']}/history", headers=headers(betrieb)))
    assert "service_order_handed_over" in [entry["action"] for entry in history["items"]]


def test_the_handover_mileage_reaches_the_car_through_an_event(client, db_session, betrieb, tech):
    """Criterion 3 / section 6: «a car left, with the mileage» — vehicle records it."""

    order = _ready_here(client, db_session, betrieb, tech)
    after = _ok(_hand_over(client, betrieb, order, mileage=42_350), 201)
    event = db_session.scalar(select(OutboxMessage).where(
        OutboxMessage.event_type == "aftersales.service_stay.departed",
        OutboxMessage.aggregate_id == uuid.UUID(after["stay"]["id"])))
    assert event is not None
    assert event.payload["departureMileage"] == 42_350
    assert event.payload["departureKind"] == "handover"
    handle_stay_departed_message(db_session, event)
    db_session.commit()
    db_session.expire_all()
    assert current_mileage(db_session, uuid.UUID(order["vehicleId"])) == 42_350


def test_a_lower_mileage_is_kept_with_its_flag(client, db_session, betrieb, tech):
    order = _ready_here(client, db_session, betrieb, tech)
    # The car's record holds a later reading than the one the desk now types (vehicle's register).
    record_odometer_reading(db_session, vehicle_id=uuid.UUID(order["vehicleId"]), value=50_000,
                            reading_date=today_in_session_zone()[0], source=OdometerSource.SERVICE_VISIT,
                            recording_tenant_id=betrieb.id)
    after = _ok(_hand_over(client, betrieb, order, mileage=41_000), 201)
    assert after["stay"]["departureMileage"] == 41_000
    assert after["stay"]["departurePreviousMileage"] == 50_000
    assert after["stay"]["departureMileageBelowPrevious"] is True


def test_check_39_handover_refused_while_the_order_is_not_ready_for_billing(client, db_session, betrieb):
    order = _arrive(client, betrieb, _open_order(client, db_session, betrieb))
    refused = _hand_over(client, betrieb, order)
    assert refused.status_code == 409, refused.text
    assert _reason(refused) == "service_stay_order_not_ready_for_billing"
    assert refused.json()["error"]["details"]["orderNumbers"] == [order["orderNumber"]]
    assert _read(client, betrieb, order["id"])["stay"]["departedAt"] is None


def test_check_40_two_orders_on_one_car_leave_in_one_step(client, db_session, betrieb, tech):
    contact = _person(db_session, betrieb)
    vehicle_id = make_vehicle(db_session)
    first = _arrive(client, betrieb, _open_order(client, db_session, betrieb, contact=contact, vehicle_id=vehicle_id))
    second = _open_order(client, db_session, betrieb, contact=contact, vehicle_id=vehicle_id)
    assert second["stay"]["id"] == first["stay"]["id"]  # the second joins the stay (check 23)
    first = _work_done_and_ready(client, betrieb, tech, first["id"])

    # One order not ready holds the car: the handover names it.
    refused = _hand_over(client, betrieb, first)
    assert refused.status_code == 409
    assert refused.json()["error"]["details"]["orderNumbers"] == [second["orderNumber"]]

    _work_done_and_ready(client, betrieb, tech, second["id"])
    first = _read(client, betrieb, first["id"])
    _ok(_hand_over(client, betrieb, first), 201)
    for order_id in (first["id"], second["id"]):
        shown = _read(client, betrieb, order_id)
        assert shown["workshopStatus"] == "handed_over"
        assert shown["stay"]["departureKind"] == "handover"
        history = _ok(client.get(f"/v1/service-orders/{order_id}/history", headers=headers(betrieb)))
        assert [e["action"] for e in history["items"]].count("service_order_handed_over") == 1
    # The car left once: a second handover finds it gone.
    again = _hand_over(client, betrieb, _read(client, betrieb, second["id"]))
    assert again.status_code == 409 and _reason(again) == "service_stay_car_not_here"


def test_check_38_with_a_kreditsperre_the_handover_needs_payment_received(client, db_session, betrieb, tech):
    """Check 38's handover part; since KAN-1005 the tick is the payment record of check 52
    (ruling 210): `tests/aftersales/test_kan1005_handover_payment.py` covers the record itself."""

    order = _ready_here(client, db_session, betrieb, tech, contact=_person(db_session, betrieb, credit_block=True))
    assert order["stay"]["handoverNeedsPayment"] is True

    refused = _hand_over(client, betrieb, order)
    assert refused.status_code == 409 and _reason(refused) == "service_stay_payment_not_recorded"
    # The old tick is no payment (an unknown field is ignored): the amount and the method are recorded.
    ticked = _hand_over(client, betrieb, order, paymentReceived=True)
    assert ticked.status_code == 409 and _reason(ticked) == "service_stay_payment_not_recorded"

    after = _ok(_hand_over(client, betrieb, order, payment={"amount": "500.00", "method": "cash"}), 201)
    assert after["stay"]["paymentReceived"] is True
    assert _stay(db_session, after).departure_record["creditBlock"] is True


def test_without_a_kreditsperre_no_payment_tick_is_asked(client, db_session, betrieb, tech):
    order = _ready_here(client, db_session, betrieb, tech)
    assert order["stay"]["handoverNeedsPayment"] is False
    after = _ok(_hand_over(client, betrieb, order), 201)
    assert after["stay"]["paymentReceived"] is None


def test_a_company_never_takes_the_car(client, db_session, betrieb, tech):
    """Criterion 3: the customer, the driver, or another person by name — never a company."""

    order = _ready_here(client, db_session, betrieb, tech, contact=make_contact(db_session, betrieb, name="Muster AG"))
    refused = _hand_over(client, betrieb, order)
    assert refused.status_code == 422 and _reason(refused) == "service_stay_taker_is_company"
    no_driver = _hand_over(client, betrieb, order, takenBy="driver")
    assert no_driver.status_code == 422 and _reason(no_driver) == "service_stay_no_driver"
    nameless = _hand_over(client, betrieb, order, takenBy="other", takenByName="  ")
    assert nameless.status_code == 422 and _reason(nameless) == "service_stay_taker_name_required"

    after = _ok(_hand_over(client, betrieb, order, takenBy="other", takenByName="Lisa Fahrerin"), 201)
    assert after["stay"]["takenByKind"] == "other"
    assert after["stay"]["takenByName"] == "Lisa Fahrerin"


def test_the_driver_takes_the_car(client, db_session, betrieb, tech):
    customer = make_contact(db_session, betrieb, name="Flotten AG")
    driver = _person(db_session, betrieb, first="Lisa", last="Fahrer")
    order = _ready_here(client, db_session, betrieb, tech, contact=customer, driverContactId=str(driver.id))
    after = _ok(_hand_over(client, betrieb, order, takenBy="driver"), 201)
    assert after["stay"]["takenByKind"] == "driver"
    assert after["stay"]["takenByName"] == "Lisa Fahrer"


def test_the_key_and_a_sound_mileage_are_required(client, db_session, betrieb, tech):
    order = _ready_here(client, db_session, betrieb, tech)
    no_key = _hand_over(client, betrieb, order, keyHandedOver=False)
    assert no_key.status_code == 422 and _reason(no_key) == "service_stay_key_not_handed_over"
    bad = _hand_over(client, betrieb, order, mileage=-1)
    assert bad.status_code == 422 and _reason(bad) == "service_stay_mileage_invalid"


def test_the_handover_takes_the_orders_version(client, db_session, betrieb, tech):
    order = _ready_here(client, db_session, betrieb, tech)
    stale = _hand_over(client, betrieb, order, request_headers=headers(betrieb, if_match=order["version"] - 1))
    assert stale.status_code == 409, stale.text
    assert _read(client, betrieb, order["id"])["stay"]["departedAt"] is None


def test_a_car_not_received_cannot_leave(client, db_session, betrieb):
    order = _open_order(client, db_session, betrieb)
    refused = _hand_over(client, betrieb, order)
    assert refused.status_code == 409 and _reason(refused) == "service_stay_car_not_here"


# --- a cancelled order whose car is here (check 41) -------------------------------------------


def test_check_41_a_cancelled_order_with_the_car_here_stays_listed_until_festhalten(client, db_session, betrieb):
    order = _cancel(client, betrieb, _arrive(client, betrieb, _open_order(client, db_session, betrieb)))
    assert order["state"] == "cancelled"
    assert order["carStillHere"] is True
    listed = _ok(client.get("/v1/service-orders", headers=headers(betrieb)))["items"]
    row = next(item for item in listed if item["id"] == order["id"])
    assert row["carStillHere"] is True

    # A time before the arrival is refused; so is one in the future.
    arrived = dt.datetime.fromisoformat(order["stay"]["arrivedAt"])
    early = _festhalten(client, betrieb, order, at=arrived - dt.timedelta(minutes=5))
    assert early.status_code == 422 and _reason(early) == "service_stay_departure_before_arrival"
    future = _festhalten(client, betrieb, order, at=dt.datetime.now(dt.UTC) + dt.timedelta(hours=1))
    assert future.status_code == 422 and _reason(future) == "service_stay_departure_in_future"
    nameless = _festhalten(client, betrieb, order, name=" ")
    assert nameless.status_code == 422 and _reason(nameless) == "service_stay_taker_name_required"

    taken_at = dt.datetime.now(dt.UTC)
    after = _ok(_festhalten(client, betrieb, order, at=taken_at), 201)
    assert after["carStillHere"] is False
    assert after["workshopStatus"] == "handed_over"
    assert after["stay"]["departureKind"] == "cancelled_order"
    assert after["stay"]["takenByName"] == "Chiara Lombardi"
    assert dt.datetime.fromisoformat(after["stay"]["departedAt"]) == taken_at
    row = next(item for item in _ok(client.get("/v1/service-orders", headers=headers(betrieb)))["items"]
               if item["id"] == order["id"])
    assert row["carStillHere"] is False
    history = _ok(client.get(f"/v1/service-orders/{order['id']}/history", headers=headers(betrieb)))
    assert "service_order_car_left" in [entry["action"] for entry in history["items"]]
    # No mileage was read: nothing goes to the car's record.
    event = db_session.scalar(select(OutboxMessage).where(
        OutboxMessage.event_type == "aftersales.service_stay.departed",
        OutboxMessage.aggregate_id == uuid.UUID(after["stay"]["id"])))
    assert event is not None and event.payload["departureMileage"] is None


def test_check_41_festhalten_refused_while_another_order_holds_the_stay(client, db_session, betrieb):
    """Review 14, finding Z1: a cancelled second order never lets go a car another order holds."""

    contact = _person(db_session, betrieb)
    vehicle_id = make_vehicle(db_session)
    live = _arrive(client, betrieb, _open_order(client, db_session, betrieb, contact=contact, vehicle_id=vehicle_id))
    cancelled = _cancel(client, betrieb, _open_order(client, db_session, betrieb, contact=contact,
                                                     vehicle_id=vehicle_id))
    refused = _festhalten(client, betrieb, cancelled)
    assert refused.status_code == 409 and _reason(refused) == "service_stay_held_by_other_order"
    assert refused.json()["error"]["details"]["orderNumbers"] == [live["orderNumber"]]
    assert _read(client, betrieb, live["id"])["stay"]["departedAt"] is None


def test_festhalten_is_for_a_cancelled_order_only(client, db_session, betrieb):
    order = _arrive(client, betrieb, _open_order(client, db_session, betrieb))
    refused = _festhalten(client, betrieb, order)
    assert refused.status_code == 409 and _reason(refused) == "service_stay_order_not_cancelled"


def test_the_handover_of_a_ready_order_takes_a_cancelled_one_along(client, db_session, betrieb, tech):
    """A cancelled order holds nothing: the handover of the ready one lets the car go for both."""

    contact = _person(db_session, betrieb)
    vehicle_id = make_vehicle(db_session)
    ready = _arrive(client, betrieb, _open_order(client, db_session, betrieb, contact=contact, vehicle_id=vehicle_id))
    cancelled = _cancel(client, betrieb, _open_order(client, db_session, betrieb, contact=contact,
                                                     vehicle_id=vehicle_id))
    assert cancelled["carStillHere"] is True
    ready = _work_done_and_ready(client, betrieb, tech, ready["id"])
    _ok(_hand_over(client, betrieb, ready), 201)
    assert _read(client, betrieb, cancelled["id"])["carStillHere"] is False


# --- who may (ruling 180, check 42) -----------------------------------------------------------


def test_check_42_a_technician_cannot_hand_over_or_record_a_departure(client, db_session, betrieb, tech):
    order = _ready_here(client, db_session, betrieb, tech)
    technician = headers(betrieb, AccessRole.TECHNICIAN, user_id=tech, if_match=order["version"])
    assert _hand_over(client, betrieb, order, request_headers=technician).status_code == 403
    assert _festhalten(client, betrieb, order, request_headers=technician).status_code == 403
    # The manager can do everything.
    manager = headers(betrieb, manager=True, if_match=order["version"])
    _ok(_hand_over(client, betrieb, order, request_headers=manager), 201)


def test_another_betrieb_finds_no_order(client, db_session, betrieb, tech):
    order = _ready_here(client, db_session, betrieb, tech)
    other = make_betrieb(client, db_session)
    refused = _hand_over(client, betrieb, order, request_headers=headers(other, if_match=order["version"]))
    assert refused.status_code == 404


def test_audit_rows_name_the_stay(client, db_session, betrieb, tech):
    order = _ready_here(client, db_session, betrieb, tech)
    after = _ok(_hand_over(client, betrieb, order), 201)
    row = db_session.scalar(select(AuditEvent).where(AuditEvent.entity_id == uuid.UUID(order["id"]),
                                                     AuditEvent.action == "service_order_handed_over"))
    assert row is not None and row.after["stayId"] == after["stay"]["id"]


def test_check_42_a_technician_cannot_cancel(client, db_session, betrieb, tech):
    order = _open_order(client, db_session, betrieb)
    refused = client.post(f"/v1/service-orders/{order['id']}/cancel", json={"reason": "Test"},
                          headers=headers(betrieb, AccessRole.TECHNICIAN, user_id=tech, if_match=order["version"]))
    assert refused.status_code == 403
    assert _read(client, betrieb, order["id"])["state"] == "accepted"


def test_criterion_7_the_name_stored_is_the_one_the_dialog_showed(client, db_session, betrieb, tech):
    """The desk sees the order's label; a rename later that day reaches the order only with the
    nightly label refresh, so the record keeps what was shown, never a name nobody saw."""

    contact = _person(db_session, betrieb, first="Nicola", last="Croci")
    order = _ready_here(client, db_session, betrieb, tech, contact=contact)
    shown = order["contact"]["label"]
    db_session.get(Contact, contact.id).last_name = "Croci-Meier"
    db_session.commit()

    after = _ok(_hand_over(client, betrieb, order), 201)
    assert after["stay"]["takenByName"] == shown == "Nicola Croci"
    assert _stay(db_session, after).departure_record["takenBy"]["name"] == shown


def test_the_read_says_which_party_is_a_company(client, db_session, betrieb, tech):
    """D12 offers neither a company customer nor a company driver (criterion 3)."""

    driver = _person(db_session, betrieb, first="Lisa", last="Fahrer")
    order = _ready_here(client, db_session, betrieb, tech, contact=make_contact(db_session, betrieb, name="Flotten AG"),
                        driverContactId=str(driver.id))
    assert order["stay"]["contactIsBusiness"] is True
    assert order["stay"]["driverIsBusiness"] is False
    person = _ready_here(client, db_session, betrieb, tech)
    assert person["stay"]["contactIsBusiness"] is False


def test_who_took_the_car_follows_a_contact_merge_and_keeps_the_name_shown(client, db_session, betrieb, tech):
    """The taker is a contact id (rule 2): a merge moves it like the orders (KAN-837); the name
    stays as D12 showed it (criterion 7)."""

    from app.aftersales.services.order_references import repoint_orders_on_contact_merge

    duplicate = _person(db_session, betrieb, first="Nicola", last="Croci")
    survivor = _person(db_session, betrieb, first="Nicola", last="Croci-Meier")
    after = _ok(_hand_over(client, betrieb, _ready_here(client, db_session, betrieb, tech, contact=duplicate)), 201)

    repoint_orders_on_contact_merge(db_session, duplicate_id=duplicate.id, target_id=survivor.id,
                                    target_label="Nicola Croci-Meier")
    db_session.commit()
    stay = _stay(db_session, after)
    assert stay.taken_by_contact_id == survivor.id
    assert stay.taken_by_name == "Nicola Croci"


def test_reconciliation_names_a_stay_whose_taker_was_merged(client, db_session, betrieb, tech):
    """Rule 10: who took the car is a contact id like the order's, watched the same way."""

    import datetime as _dt

    from sqlalchemy import update

    from app.aftersales import reconciliation
    from app.contact.models.contact import ContactLifecycleStatus
    from app.core.reconciliation import StateCheck, find_rows_in_state

    label = "service_stay.taken_by_contact_id names a merged contact"
    check = next(c for c in reconciliation.CHECKS if isinstance(c, StateCheck) and c.label == label)
    contact = _person(db_session, betrieb)
    after = _ok(_hand_over(client, betrieb, _ready_here(client, db_session, betrieb, tech, contact=contact)), 201)
    assert find_rows_in_state(db_session, check) == []

    db_session.execute(update(Contact).where(Contact.id == contact.id).values(
        lifecycle_status=ContactLifecycleStatus.MERGED, updated_at=_dt.datetime(2026, 1, 1, tzinfo=_dt.UTC)))
    db_session.commit()
    assert [row for row, _ in find_rows_in_state(db_session, check)] == [uuid.UUID(after["stay"]["id"])]


def test_kan1232_a_handover_below_this_stays_arrival_is_flagged_before_any_event_arrives(
    client, db_session, betrieb, tech
):
    """KAN-1232: the arrival's reading reaches the vehicle only by event, delivered by the worker (none
    on staging). Until then the handover compared against the vehicle's earlier reading — or none —
    and a departure below this stay's own arrival went unflagged. The last known reading is the higher
    of the vehicle's and the arrival's; the read hands the dialog that same value."""

    order = _arrive(client, betrieb, _open_order(client, db_session, betrieb), mileage=42_180)
    order = _work_done_and_ready(client, betrieb, tech, order["id"])
    # No `aftersales.service_stay…` event delivered: the vehicle has no reading of this visit.
    assert current_mileage(db_session, uuid.UUID(order["vehicleId"])) is None
    assert order["stay"]["handoverPreviousMileage"] == 42_180

    after = _ok(_hand_over(client, betrieb, order, mileage=42_000), 201)
    assert after["stay"]["departureMileage"] == 42_000
    assert after["stay"]["departurePreviousMileage"] == 42_180
    assert after["stay"]["departureMileageBelowPrevious"] is True
    assert _stay(db_session, after).departure_record["previousMileage"] == 42_180
    assert after["stay"]["handoverPreviousMileage"] is None


def test_kan1232_the_vehicles_later_reading_still_wins_over_the_arrival(client, db_session, betrieb, tech):
    order = _arrive(client, betrieb, _open_order(client, db_session, betrieb), mileage=42_180)
    record_odometer_reading(db_session, vehicle_id=uuid.UUID(order["vehicleId"]), value=50_000,
                            reading_date=today_in_session_zone()[0], source=OdometerSource.SERVICE_VISIT,
                            recording_tenant_id=betrieb.id)
    db_session.commit()
    order = _work_done_and_ready(client, betrieb, tech, order["id"])
    assert order["stay"]["handoverPreviousMileage"] == 50_000
