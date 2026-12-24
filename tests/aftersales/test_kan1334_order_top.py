"""KAN-1334 point 1: the top of a workshop order shows the customer's phone, the car's plate
and its mileage. The order read carries `contactPhone` — the contact's usable phone from its
projections (ADR-067: not closed, not «Nicht verwenden»; the primary of its type, else the
oldest), the mobile first, then the landline, then the work number, through
`contact.public.contact_phone_to_call` — and `vehiclePlate`: a known car's current plate in the
caller's group's register (`vehicle.public.current_plates`), a car before its VIN its
configuration's plate. Next to the existing `vehicleMileage`; neither is stored on the order."""

from __future__ import annotations

import datetime as dt
import uuid

from app.contact.models.contact import ContactPhone, PhoneType
from tests.aftersales.service_order_support import (
    create_order,
    headers,
    make_betrieb,
    make_car_before_vin,
    make_contact,
    make_vehicle,
)
from tests.plate_support import seed_plate


def _phone(db, contact, e164: str, *, primary: bool, created: dt.datetime, kind: PhoneType = PhoneType.MOBILE,
           closed: bool = False, do_not_use: bool = False) -> None:
    db.add(ContactPhone(
        group_id=contact.group_id, contact_id=contact.id, phone_type=kind, phone_e164=e164,
        phone_normalised=e164.lstrip("+"), is_primary=primary, created_at=created,
        valid_to=created + dt.timedelta(days=2) if closed else None, do_not_use=do_not_use,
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
    _phone(db_session, contact, "+41791234560", primary=False, created=early)
    _phone(db_session, contact, "+41791234567", primary=True, created=early + dt.timedelta(days=1))
    order = _order(client, db_session, betrieb, contact)
    seed_plate(db_session, vehicle_id=uuid.UUID(order["vehicleId"]), group_id=betrieb.group_id, plate="ZH 133401",
               recording_tenant_id=betrieb.id)
    db_session.commit()

    read = client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb))

    assert read.status_code == 200, read.text
    assert read.json()["contactPhone"] == "+41791234567"
    assert read.json()["vehiclePlate"] == "ZH 133401"


def test_without_a_primary_the_oldest_usable_mobile_is_shown(client, db_session):
    betrieb = make_betrieb(client, db_session)
    contact = make_contact(db_session, betrieb)
    early = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
    _phone(db_session, contact, "+41791110001", primary=False, created=early + dt.timedelta(days=1))
    _phone(db_session, contact, "+41791110000", primary=False, created=early)

    order = _order(client, db_session, betrieb, contact)

    assert order["contactPhone"] == "+41791110000"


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


EARLY = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)


def test_a_closed_or_do_not_use_number_is_never_offered(client, db_session):
    betrieb = make_betrieb(client, db_session)
    contact = make_contact(db_session, betrieb)
    _phone(db_session, contact, "+41790000001", primary=True, created=EARLY, do_not_use=True)
    _phone(db_session, contact, "+41790000002", primary=False, created=EARLY + dt.timedelta(days=1), closed=True)
    _phone(db_session, contact, "+41790000003", primary=False, created=EARLY + dt.timedelta(days=2))

    order = _order(client, db_session, betrieb, contact)

    assert order["contactPhone"] == "+41790000003"


def test_only_unusable_numbers_read_null(client, db_session):
    betrieb = make_betrieb(client, db_session)
    contact = make_contact(db_session, betrieb)
    _phone(db_session, contact, "+41790000004", primary=True, created=EARLY, closed=True)

    assert _order(client, db_session, betrieb, contact)["contactPhone"] is None


def test_the_mobile_comes_before_an_older_primary_landline(client, db_session):
    betrieb = make_betrieb(client, db_session)
    contact = make_contact(db_session, betrieb)
    _phone(db_session, contact, "+41440000001", primary=True, created=EARLY, kind=PhoneType.LANDLINE)
    _phone(db_session, contact, "+41790000005", primary=True, created=EARLY + dt.timedelta(days=1))

    assert _order(client, db_session, betrieb, contact)["contactPhone"] == "+41790000005"


def test_without_a_mobile_the_landline_then_the_work_number(client, db_session):
    betrieb = make_betrieb(client, db_session)
    contact = make_contact(db_session, betrieb)
    _phone(db_session, contact, "+41580000001", primary=True, created=EARLY, kind=PhoneType.WORK)
    _phone(db_session, contact, "+41440000002", primary=True, created=EARLY + dt.timedelta(days=1), kind=PhoneType.LANDLINE)

    assert _order(client, db_session, betrieb, contact)["contactPhone"] == "+41440000002"


def test_a_car_before_its_vin_shows_its_configurations_plate(client, db_session):
    betrieb = make_betrieb(client, db_session)
    contact = make_contact(db_session, betrieb)
    configuration_id = make_car_before_vin(db_session, betrieb, plate="ZH 862 001")

    response = create_order(client, betrieb, contact.id, None, vehicleConfigurationId=str(configuration_id))

    assert response.status_code == 201, response.text
    assert response.json()["vehicleId"] is None
    assert response.json()["vehiclePlate"] == "ZH 862 001"


def test_another_groups_order_is_not_found_so_its_phone_never_shows(client, db_session):
    betrieb = make_betrieb(client, db_session)
    other = make_betrieb(client, db_session)
    contact = make_contact(db_session, betrieb)
    _phone(db_session, contact, "+41790000006", primary=True, created=EARLY)
    order = _order(client, db_session, betrieb, contact)

    read = client.get(f"/v1/service-orders/{order['id']}", headers=headers(other))

    assert read.status_code == 404
    assert "+41790000006" not in read.text
