"""KAN-1005 criterion 9 — the payment at the handover (ruling 210 of 5.12.2026; build slice 1,
table 3.4, check 52; ADR-276). With a Kreditsperre the handover is refused until the payment
is recorded: the amount, how it was paid (cash, card, TWINT, transfer), who took it and when.
It replaces the tick «payment received». A wrong entry is corrected by a new entry with a
reason; the record cannot be changed, also not directly in the database. A stay handed over
with the tick before reads as «recorded as a tick, amount not known». On Postgres.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.aftersales.models.stay_payment import PaymentMethod, ServiceStayPayment
from app.core.append_only import REFUSING_TABLES
from app.core.audit_model import AuditEvent
from app.core.auth import AccessRole
from tests.aftersales.service_order_support import headers, make_betrieb, make_vehicle
from tests.aftersales.test_kan817_departure import (
    _arrive,
    _hand_over,
    _ok,
    _open_order,
    _person,
    _read,
    _ready_here,
    _reason,
    _stay,
    _work_done_and_ready,
)
from tests.append_only_support import assert_delete_refused, assert_update_refused
from tests.identity_support import create_user


@pytest.fixture()
def betrieb(client, db_session):
    return make_betrieb(client, db_session)


@pytest.fixture()
def tech(client, betrieb) -> uuid.UUID:
    user = create_user(client, str(betrieb.id), firstName="Marco", lastName="Mechaniker", role="technician",
                       accessRoles=["technician"], isDealerManager=False)
    return uuid.UUID(user["id"])


def _blocked_ready(client, db, betrieb, tech) -> dict:
    return _ready_here(client, db, betrieb, tech, contact=_person(db, betrieb, credit_block=True))


def _entries(db, stay_id: str) -> list[ServiceStayPayment]:
    db.expire_all()
    return list(
        db.scalars(
            select(ServiceStayPayment)
            .where(ServiceStayPayment.stay_id == uuid.UUID(stay_id))
            .order_by(ServiceStayPayment.taken_at, ServiceStayPayment.id)
        )
    )


def _total(client, betrieb, order: dict) -> str:
    """What the order costs the customer: its package's rounded total («Rechnungsbereit»)."""

    billing = _ok(client.get(f"/v1/service-orders/{order['id']}/billing", headers=headers(betrieb)))
    return billing["package"]["roundedTotal"]


def _correct(client, betrieb, order: dict, payment_id: str, **body):
    payload = {"amount": "100.00", "method": "card", "reason": "Falscher Betrag getippt", **body}
    return client.post(
        f"/v1/service-orders/{order['id']}/handover-payments/{payment_id}/corrections",
        json=payload, headers=headers(betrieb, if_match=order["version"]),
    )


def test_check_52_the_handover_records_amount_method_who_and_when(client, db_session, betrieb, tech):
    order = _blocked_ready(client, db_session, betrieb, tech)

    refused = _hand_over(client, betrieb, order)
    assert refused.status_code == 409 and _reason(refused) == "service_stay_payment_not_recorded"

    total = _total(client, betrieb, order)
    after = _ok(_hand_over(client, betrieb, order, payment={"amount": total, "method": "twint"}), 201)

    stay = after["stay"]
    assert stay["paymentReceived"] is True
    assert stay["paymentAmountUnknown"] is False
    [payment] = stay["payments"]
    assert payment["amount"] == total and payment["method"] == "twint"
    assert payment["takenBy"] == str(betrieb.user_id) and payment["takenByLabel"]
    assert payment["takenAt"] == stay["departedAt"]
    assert payment["correctsPaymentId"] is None and payment["correctedById"] is None
    # The handover record keeps the payment as the desk recorded it (criterion 7 of KAN-817).
    record = _stay(db_session, after).departure_record
    assert record["payment"]["amount"] == total and record["payment"]["method"] == "twint"
    [row] = _entries(db_session, stay["id"])
    assert row.method is PaymentMethod.TWINT and row.taken_by == betrieb.user_id


@pytest.mark.parametrize("method", ["cash", "card", "twint", "transfer"])
def test_each_of_the_four_methods_is_taken(client, db_session, betrieb, tech, method):
    order = _blocked_ready(client, db_session, betrieb, tech)
    after = _ok(_hand_over(client, betrieb, order, payment={"amount": _total(client, betrieb, order), "method": method}), 201)
    assert after["stay"]["payments"][0]["method"] == method


@pytest.mark.parametrize(
    ("payment", "status"),
    [
        ({"amount": "0.00", "method": "cash"}, 422),
        ({"amount": "-10.00", "method": "cash"}, 422),
        ({"amount": "10.005", "method": "cash"}, 422),
        ({"amount": "10.00", "method": "cheque"}, 422),
        ({"method": "cash"}, 422),
    ],
)
def test_an_invalid_payment_is_refused_and_the_car_stays(client, db_session, betrieb, tech, payment, status):
    order = _blocked_ready(client, db_session, betrieb, tech)
    refused = _hand_over(client, betrieb, order, payment=payment)
    assert refused.status_code == status, refused.text
    assert _read(client, betrieb, order["id"])["stay"]["departedAt"] is None


def test_without_a_kreditsperre_no_payment_is_asked_or_taken(client, db_session, betrieb, tech):
    order = _ready_here(client, db_session, betrieb, tech)
    refused = _hand_over(client, betrieb, order, payment={"amount": "10.00", "method": "cash"})
    assert refused.status_code == 422 and _reason(refused) == "service_stay_payment_not_asked"

    after = _ok(_hand_over(client, betrieb, order), 201)
    assert after["stay"]["payments"] == [] and after["stay"]["paymentAmountUnknown"] is False


def test_a_wrong_entry_is_corrected_by_a_new_entry_with_a_reason(client, db_session, betrieb, tech):
    order = _ok(_hand_over(client, betrieb, _blocked_ready(client, db_session, betrieb, tech),
                           payment={"amount": "500.00", "method": "cash"}), 201)
    first = order["stay"]["payments"][0]

    no_reason = _correct(client, betrieb, order, first["id"], reason="  ")
    assert no_reason.status_code == 422 and _reason(no_reason) == "service_stay_payment_correction_reason_required"
    stale = client.post(
        f"/v1/service-orders/{order['id']}/handover-payments/{first['id']}/corrections",
        json={"amount": "500.00", "method": "card", "reason": "x"},
        headers=headers(betrieb, if_match=order["version"] - 1),
    )
    assert stale.status_code == 409

    total = _total(client, betrieb, order)
    corrected = _ok(_correct(client, betrieb, order, first["id"], amount=total, method="card"), 201)

    old, new = corrected["stay"]["payments"]
    assert old["id"] == first["id"] and old["amount"] == "500.00" and old["method"] == "cash"  # never changed
    assert old["correctedById"] == new["id"]
    assert new["amount"] == total and new["method"] == "card"
    assert new["correctsPaymentId"] == first["id"] and new["correctionReason"] == "Falscher Betrag getippt"
    assert new["correctedById"] is None
    assert corrected["version"] == order["version"] + 1
    history = db_session.scalars(
        select(AuditEvent).where(
            AuditEvent.entity_id == uuid.UUID(order["id"]), AuditEvent.action == "service_stay_payment_corrected"
        )
    ).all()
    assert len(history) == 1 and history[0].after["amount"] == total

    # An entry is corrected once: the latest is corrected next.
    again = _correct(client, betrieb, corrected, first["id"])
    assert again.status_code == 409 and _reason(again) == "service_stay_payment_already_corrected"
    # D2 = A is the handover's rule: a correction records what was really received, also less
    # than the total (the car has left; the record must not keep an amount never taken).
    third = _ok(_correct(client, betrieb, corrected, new["id"], amount="1.00", reason="Kasse: nur CHF 1.00"), 201)
    assert [p["amount"] for p in third["stay"]["payments"]] == ["500.00", total, "1.00"]


def test_a_payment_of_another_betrieb_or_order_is_not_found(client, db_session, betrieb, tech):
    order = _ok(_hand_over(client, betrieb, _blocked_ready(client, db_session, betrieb, tech),
                           payment={"amount": "500.00", "method": "cash"}), 201)
    payment_id = order["stay"]["payments"][0]["id"]
    other = make_betrieb(client, db_session)
    response = client.post(
        f"/v1/service-orders/{order['id']}/handover-payments/{payment_id}/corrections",
        json={"amount": "1.00", "method": "cash", "reason": "x"},
        headers=headers(other, if_match=order["version"]),
    )
    assert response.status_code == 404
    unknown = _correct(client, betrieb, order, str(uuid.uuid4()))
    assert unknown.status_code == 404


def test_a_technician_cannot_correct_a_payment(client, db_session, betrieb, tech):
    order = _ok(_hand_over(client, betrieb, _blocked_ready(client, db_session, betrieb, tech),
                           payment={"amount": "500.00", "method": "cash"}), 201)
    response = client.post(
        f"/v1/service-orders/{order['id']}/handover-payments/{order['stay']['payments'][0]['id']}/corrections",
        json={"amount": "1.00", "method": "cash", "reason": "x"},
        headers=headers(betrieb, AccessRole.TECHNICIAN, user_id=tech, if_match=order["version"]),
    )
    assert response.status_code == 403


def test_a_stay_ticked_before_reads_as_amount_not_known(client, db_session, betrieb, tech):
    """No backfill: a stay handed over with the tick keeps it, and no amount is invented."""

    order = _ok(_hand_over(client, betrieb, _blocked_ready(client, db_session, betrieb, tech),
                           payment={"amount": "500.00", "method": "cash"}), 201)
    # What a stay handed over before KAN-1005 is: the tick, and no entry (inserted raw: the table refuses DELETE).
    stay_id = order["stay"]["id"]
    later = _ok(_hand_over(client, betrieb, _ready_here(client, db_session, betrieb, tech), payment=None), 201)
    row = _stay(db_session, later)
    row.payment_received = True
    db_session.commit()

    shown = _read(client, betrieb, later["id"])["stay"]
    assert shown["paymentReceived"] is True and shown["payments"] == []
    assert shown["paymentAmountUnknown"] is True
    assert _read(client, betrieb, order["id"])["stay"]["paymentAmountUnknown"] is False
    assert len(_entries(db_session, stay_id)) == 1


def test_the_database_refuses_a_change_of_a_payment(client, db_session, betrieb, tech, engine):
    assert "service_stay_payment" in REFUSING_TABLES
    order = _ok(_hand_over(client, betrieb, _blocked_ready(client, db_session, betrieb, tech),
                           payment={"amount": "500.00", "method": "cash"}), 201)
    payment_id = order["stay"]["payments"][0]["id"]

    assert_update_refused(engine, "service_stay_payment", uuid.UUID(payment_id), "amount", 1)
    assert_delete_refused(engine, "service_stay_payment", uuid.UUID(payment_id))
    [row] = _entries(db_session, order["stay"]["id"])
    assert str(row.amount) == "500.00"


def test_d2_a_payment_below_the_total_is_refused_naming_what_is_missing(client, db_session, betrieb, tech):
    """KAN-1005 D2 = A (Anto, 2026-12-07): with a Kreditsperre the amount is at least the total of the
    orders that leave; less is refused with the total and what is missing, more is taken."""

    order = _blocked_ready(client, db_session, betrieb, tech)
    total = Decimal(_total(client, betrieb, order))
    short = total - Decimal("0.05")

    refused = _hand_over(client, betrieb, order, payment={"amount": str(short), "method": "cash"})
    assert refused.status_code == 409 and _reason(refused) == "service_stay_payment_below_total"
    details = refused.json()["error"]["details"]
    assert details["total"] == str(total) and details["missing"] == "0.05" and details["amount"] == str(short)
    assert _read(client, betrieb, order["id"])["stay"]["departedAt"] is None  # the car stays

    over = _ok(_hand_over(client, betrieb, order, payment={"amount": str(total + 1), "method": "cash"}), 201)
    assert over["stay"]["payments"][0]["amount"] == str(total + 1)


def test_d2_the_total_is_every_order_that_leaves(client, db_session, betrieb, tech):
    """Two orders on one car leave in one step (check 40): the payment covers both."""

    contact = _person(db_session, betrieb, credit_block=True)
    vehicle_id = make_vehicle(db_session)
    first = _arrive(client, betrieb, _open_order(client, db_session, betrieb, contact=contact, vehicle_id=vehicle_id))
    second = _open_order(client, db_session, betrieb, contact=contact, vehicle_id=vehicle_id)
    _work_done_and_ready(client, betrieb, tech, first["id"])
    second = _work_done_and_ready(client, betrieb, tech, second["id"])
    first = _read(client, betrieb, first["id"])
    both = Decimal(_total(client, betrieb, first)) + Decimal(_total(client, betrieb, second))

    one = _hand_over(client, betrieb, first, payment={"amount": _total(client, betrieb, first), "method": "card"})
    assert one.status_code == 409 and one.json()["error"]["details"]["total"] == str(both)
    _ok(_hand_over(client, betrieb, first, payment={"amount": str(both), "method": "card"}), 201)


def test_kan1073_the_order_read_carries_the_total_of_every_order_that_leaves(client, db_session, betrieb, tech):
    """KAN-1073: D12 shows what the payment must cover. With a Kreditsperre the stay's read carries
    `handoverTotal`, the sum the refusal counts (every live order of the stay); none without one."""

    contact = _person(db_session, betrieb, credit_block=True)
    vehicle_id = make_vehicle(db_session)
    first = _arrive(client, betrieb, _open_order(client, db_session, betrieb, contact=contact, vehicle_id=vehicle_id))
    second = _open_order(client, db_session, betrieb, contact=contact, vehicle_id=vehicle_id)
    _work_done_and_ready(client, betrieb, tech, first["id"])
    second = _work_done_and_ready(client, betrieb, tech, second["id"])
    first = _read(client, betrieb, first["id"])
    both = Decimal(_total(client, betrieb, first)) + Decimal(_total(client, betrieb, second))

    for order in (first, _read(client, betrieb, second["id"])):
        assert order["stay"]["handoverNeedsPayment"] is True
        assert Decimal(order["stay"]["handoverTotal"]) == both

    # The total shown is the one the handover takes.
    left = _ok(_hand_over(client, betrieb, first, payment={"amount": first["stay"]["handoverTotal"], "method": "card"}), 201)
    assert left["stay"]["handoverTotal"] is None  # the car has left: nothing more to pay at the handover


def test_kan1073_without_a_kreditsperre_the_read_carries_no_handover_total(client, db_session, betrieb, tech):
    order = _ready_here(client, db_session, betrieb, tech)
    stay = _read(client, betrieb, order["id"])["stay"]
    assert stay["handoverNeedsPayment"] is False and stay["handoverTotal"] is None
