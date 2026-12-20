"""KAN-1248 (hand run of slice 1, 2026-12-19): D1's chip «In der Werkstatt» (slice 1, section 4)
— every order whose car is in the house now: its stay arrived and has not departed, whatever the
order's state. An order not received yet, and one whose car has left, are not in it."""

import datetime as dt

import pytest

from tests.aftersales.service_order_support import create_order, headers, make_betrieb, make_contact, make_vehicle


@pytest.fixture()
def betrieb(client, db_session):
    return make_betrieb(client, db_session)


def _ok(response, status: int = 200) -> dict:
    assert response.status_code == status, response.text
    return response.json()


def _order(client, db_session, betrieb) -> dict:
    contact = make_contact(db_session, betrieb)
    return _ok(create_order(client, betrieb, contact.id, make_vehicle(db_session)), 201)


def _arrive(client, betrieb, order: dict) -> dict:
    return _ok(client.post(f"/v1/service-orders/{order['id']}/arrival", json={"mileage": 42_000},
                           headers=headers(betrieb, if_match=order["version"])), 201)


def _cancel(client, betrieb, order: dict) -> dict:
    return _ok(client.post(f"/v1/service-orders/{order['id']}/cancel", json={"reason": "Kunde zieht zurück"},
                           headers=headers(betrieb, if_match=order["version"])))


def _in_workshop(client, betrieb) -> list[str]:
    page = _ok(client.get("/v1/service-orders?chip=in_workshop", headers=headers(betrieb)))
    assert page["total"] == len(page["items"])
    return sorted(item["id"] for item in page["items"])


def test_in_the_workshop_lists_the_orders_whose_car_is_here(client, db_session, betrieb):
    not_received = _order(client, db_session, betrieb)
    here = _arrive(client, betrieb, _order(client, db_session, betrieb))
    # Cancelled with the car still in the house (check 41): the car is here, so it is listed.
    cancelled_here = _cancel(client, betrieb, _arrive(client, betrieb, _order(client, db_session, betrieb)))
    # Cancelled, and the car let go («Fahrzeug geht: festhalten»): it has left.
    gone = _cancel(client, betrieb, _arrive(client, betrieb, _order(client, db_session, betrieb)))
    _ok(client.post(f"/v1/service-orders/{gone['id']}/cancelled-departure",
                    json={"takenByName": "Chiara Lombardi", "departedAt": dt.datetime.now(dt.UTC).isoformat()},
                    headers=headers(betrieb, if_match=gone["version"])), 201)

    assert _in_workshop(client, betrieb) == sorted([here["id"], cancelled_here["id"]])
    assert not_received["id"] not in _in_workshop(client, betrieb)


def test_in_the_workshop_is_scoped_to_the_betrieb(client, db_session, betrieb):
    _arrive(client, betrieb, _order(client, db_session, betrieb))
    other = make_betrieb(client, db_session)

    assert _in_workshop(client, other) == []
