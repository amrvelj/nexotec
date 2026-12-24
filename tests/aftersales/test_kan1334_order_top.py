"""KAN-1334 point 1: the top of a workshop order shows the customer's phone, the car's plate
and its mileage. The order read carries `contactPhone` (the contact's primary phone, else the
first entered, read through `contact.public` inside the caller's group) and `vehiclePlate`
(the car's current plate in the caller's group's register, `vehicle.public.current_plates`),
next to the existing `vehicleMileage`. Neither is stored on the order."""

from __future__ import annotations

import datetime as dt
import uuid

from app.contact.models.contact import ContactPhone, PhoneType
from tests.aftersales.service_order_support import create_order, headers, make_betrieb, make_contact, make_vehicle
from tests.plate_support import seed_plate


def _phone(db, contact, e164: str, *, primary: bool, created: dt.datetime) -> None:
    db.add(ContactPhone(
        group_id=contact.group_id, contact_id=contact.id, phone_type=PhoneType.MOBILE, phone_e164=e164,
        phone_normalised=e164.lstrip("+"), is_primary=primary, created_at=created,
    ))
    db.commit()


def _order(client, db, betrieb, contact) -> dict:
    response = create_order(client, betrieb, contact.id, make_vehicle(db))
    assert response.status_code == 201, response.text
    return response.json()


def test_the_order_read_carries_the_primary_phone_and_the_current_plate(client, db_session):
    betrieb = make_betrieb(client, db_session)
    contact = make_contact(db_session, betrieb)
    early = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
    _phone(db_session, contact, "+41441234567", primary=False, created=early)
    _phone(db_session, contact, "+41791234567", primary=True, created=early + dt.timedelta(days=1))
    order = _order(client, db_session, betrieb, contact)
    seed_plate(db_session, vehicle_id=uuid.UUID(order["vehicleId"]), group_id=betrieb.group_id, plate="ZH 133401",
               recording_tenant_id=betrieb.id)
    db_session.commit()

    read = client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb))

    assert read.status_code == 200, read.text
    assert read.json()["contactPhone"] == "+41791234567"
    assert read.json()["vehiclePlate"] == "ZH 133401"


def test_without_a_primary_the_first_entered_phone_is_shown(client, db_session):
    betrieb = make_betrieb(client, db_session)
    contact = make_contact(db_session, betrieb)
    early = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
    _phone(db_session, contact, "+41791110000", primary=False, created=early + dt.timedelta(days=1))
    _phone(db_session, contact, "+41441110000", primary=False, created=early)

    order = _order(client, db_session, betrieb, contact)

    assert order["contactPhone"] == "+41441110000"


def test_no_phone_and_no_plate_read_null(client, db_session):
    betrieb = make_betrieb(client, db_session)
    contact = make_contact(db_session, betrieb)

    order = _order(client, db_session, betrieb, contact)

    assert order["contactPhone"] is None
    assert order["vehiclePlate"] is None


def test_another_groups_plate_is_never_shown(client, db_session):
    betrieb = make_betrieb(client, db_session)
    contact = make_contact(db_session, betrieb)
    order = _order(client, db_session, betrieb, contact)
    seed_plate(db_session, vehicle_id=uuid.UUID(order["vehicleId"]), group_id=uuid.uuid4(), plate="BE 999999")
    db_session.commit()

    read = client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb))

    assert read.json()["vehiclePlate"] is None
