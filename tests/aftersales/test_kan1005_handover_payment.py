"""KAN-1005 criterion 9 — the payment at the handover (ruling 210 of 5.12.2026; build slice 1,
table 3.4, check 52; ADR-276). With a Kreditsperre the handover is refused until the payment
is recorded: the amount, how it was paid (cash, card, TWINT, transfer), who took it and when.
It replaces the tick «payment received». A wrong entry is corrected by a new entry with a
reason; the record cannot be changed, also not directly in the database. A stay handed over
with the tick before reads as «recorded as a tick, amount not known». On Postgres.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.aftersales.models.stay_payment import PaymentMethod, ServiceStayPayment
from app.core.append_only import REFUSING_TABLES
from app.core.audit_model import AuditEvent
from app.core.auth import AccessRole
from tests.aftersales.service_order_support import headers, make_betrieb
from tests.aftersales.test_kan817_departure import _hand_over, _ok, _person, _read, _ready_here, _reason, _stay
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

    after = _ok(_hand_over(client, betrieb, order, payment={"amount": "129.25", "method": "twint"}), 201)

    stay = after["stay"]
    assert stay["paymentReceived"] is True
    assert stay["paymentAmountUnknown"] is False
    [payment] = stay["payments"]
    assert payment["amount"] == "129.25" and payment["method"] == "twint"
    assert payment["takenBy"] == str(betrieb.user_id) and payment["takenByLabel"]
    assert payment["takenAt"] == stay["departedAt"]
    assert payment["correctsPaymentId"] is None and payment["correctedById"] is None
    # The handover record keeps the payment as the desk recorded it (criterion 7 of KAN-817).
    record = _stay(db_session, after).departure_record
    assert record["payment"]["amount"] == "129.25" and record["payment"]["method"] == "twint"
    [row] = _entries(db_session, stay["id"])
    assert row.method is PaymentMethod.TWINT and row.taken_by == betrieb.user_id


@pytest.mark.parametrize("method", ["cash", "card", "twint", "transfer"])
def test_each_of_the_four_methods_is_taken(client, db_session, betrieb, tech, method):
    order = _blocked_ready(client, db_session, betrieb, tech)
    after = _ok(_hand_over(client, betrieb, order, payment={"amount": "50.00", "method": method}), 201)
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
                           payment={"amount": "120.00", "method": "cash"}), 201)
    first = order["stay"]["payments"][0]

    no_reason = _correct(client, betrieb, order, first["id"], reason="  ")
    assert no_reason.status_code == 422 and _reason(no_reason) == "service_stay_payment_correction_reason_required"
    stale = client.post(
        f"/v1/service-orders/{order['id']}/handover-payments/{first['id']}/corrections",
        json={"amount": "129.25", "method": "card", "reason": "x"},
        headers=headers(betrieb, if_match=order["version"] - 1),
    )
    assert stale.status_code == 409

    corrected = _ok(_correct(client, betrieb, order, first["id"], amount="129.25", method="card"), 201)

    old, new = corrected["stay"]["payments"]
    assert old["id"] == first["id"] and old["amount"] == "120.00" and old["method"] == "cash"  # never changed
    assert old["correctedById"] == new["id"]
    assert new["amount"] == "129.25" and new["method"] == "card"
    assert new["correctsPaymentId"] == first["id"] and new["correctionReason"] == "Falscher Betrag getippt"
    assert new["correctedById"] is None
    assert corrected["version"] == order["version"] + 1
    history = db_session.scalars(
        select(AuditEvent).where(
            AuditEvent.entity_id == uuid.UUID(order["id"]), AuditEvent.action == "service_stay_payment_corrected"
        )
    ).all()
    assert len(history) == 1 and history[0].after["amount"] == "129.25"

    # An entry is corrected once: the latest is corrected next.
    again = _correct(client, betrieb, corrected, first["id"])
    assert again.status_code == 409 and _reason(again) == "service_stay_payment_already_corrected"
    third = _ok(_correct(client, betrieb, corrected, new["id"], amount="130.00", reason="Rundung"), 201)
    assert [p["amount"] for p in third["stay"]["payments"]] == ["120.00", "129.25", "130.00"]


def test_a_payment_of_another_betrieb_or_order_is_not_found(client, db_session, betrieb, tech):
    order = _ok(_hand_over(client, betrieb, _blocked_ready(client, db_session, betrieb, tech),
                           payment={"amount": "120.00", "method": "cash"}), 201)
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
                           payment={"amount": "120.00", "method": "cash"}), 201)
    response = client.post(
        f"/v1/service-orders/{order['id']}/handover-payments/{order['stay']['payments'][0]['id']}/corrections",
        json={"amount": "1.00", "method": "cash", "reason": "x"},
        headers=headers(betrieb, AccessRole.TECHNICIAN, user_id=tech, if_match=order["version"]),
    )
    assert response.status_code == 403


def test_a_stay_ticked_before_reads_as_amount_not_known(client, db_session, betrieb, tech):
    """No backfill: a stay handed over with the tick keeps it, and no amount is invented."""

    order = _ok(_hand_over(client, betrieb, _blocked_ready(client, db_session, betrieb, tech),
                           payment={"amount": "120.00", "method": "cash"}), 201)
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
                           payment={"amount": "120.00", "method": "cash"}), 201)
    payment_id = order["stay"]["payments"][0]["id"]

    assert_update_refused(engine, "service_stay_payment", uuid.UUID(payment_id), "amount", 1)
    assert_delete_refused(engine, "service_stay_payment", uuid.UUID(payment_id))
    [row] = _entries(db_session, order["stay"]["id"])
    assert str(row.amount) == "120.00"
