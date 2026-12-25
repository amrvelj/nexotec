"""KAN-950: the order overview shows the car's Stammnummer beside its VIN (Anto, 2026-11-13). The
order read carries `vehicleStammnummer` — the vehicle record's own, read through
`vehicle.public.stammnummern` on every read and never stored on the order; null for a record without
one and for a car before its VIN, which has no record yet."""

from __future__ import annotations

import uuid

from sqlalchemy import event

from app.vehicle.models.vehicle_mdm import VehicleMdm
from app.vehicle.public import stammnummern
from app.vehicle.services import vehicle_mdm as vehicle_mdm_service
from tests.aftersales.service_order_support import (
    add_job,
    create_order,
    headers,
    make_betrieb,
    make_car_before_vin,
    make_contact,
    make_vehicle,
)
from tests.vin_support import unique_vin


def _vehicle(db, stammnummer: str) -> uuid.UUID:
    record = vehicle_mdm_service.create_vehicle_mdm(
        db, vin=unique_vin(), catalogue_variant_id=None, stammnummer=stammnummer
    )
    db.commit()
    return record.id


def _order(client, db, betrieb, vehicle_id: uuid.UUID) -> dict:
    response = create_order(client, betrieb, make_contact(db, betrieb).id, vehicle_id)
    assert response.status_code == 201, response.text
    return response.json()


def test_the_order_read_carries_the_records_stammnummer(client, db_session):
    betrieb = make_betrieb(client, db_session)
    order = _order(client, db_session, betrieb, _vehicle(db_session, "900911001"))

    read = client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb))

    assert read.status_code == 200, read.text
    assert read.json()["vehicleStammnummer"] == "900911001"
    # A write answers the whole order: the same fact, not a gap until the next read.
    assert order["vehicleStammnummer"] == "900911001"
    assert add_job(client, betrieb, order)["vehicleStammnummer"] == "900911001"


def test_a_stammnummer_entered_on_the_record_later_shows_on_the_next_read(client, db_session):
    betrieb = make_betrieb(client, db_session)
    vehicle_id = make_vehicle(db_session)
    order = _order(client, db_session, betrieb, vehicle_id)
    assert order["vehicleStammnummer"] is None

    record = db_session.get(VehicleMdm, vehicle_id)
    record.stammnummer = "900911002"
    db_session.commit()

    read = client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb))
    assert read.json()["vehicleStammnummer"] == "900911002"


def test_a_car_before_its_vin_has_none(client, db_session):
    betrieb = make_betrieb(client, db_session)
    configuration_id = make_car_before_vin(db_session, betrieb, plate="ZH 950 001")

    response = create_order(
        client, betrieb, make_contact(db_session, betrieb).id, None, vehicleConfigurationId=str(configuration_id)
    )

    assert response.status_code == 201, response.text
    assert response.json()["vehicleId"] is None
    assert response.json()["vehicleStammnummer"] is None


def test_the_stammnummern_of_many_cars_are_one_read(db_session, engine):
    with_one, with_another = _vehicle(db_session, "900911003"), _vehicle(db_session, "900911004")
    without = make_vehicle(db_session)
    statements: list[str] = []

    def record(_conn, _cursor, statement, *_args) -> None:
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        found = stammnummern(db_session, vehicle_ids=[with_one, with_another, without, uuid.uuid4(), with_one])
        nothing_asked = stammnummern(db_session, vehicle_ids=[])
    finally:
        event.remove(engine, "before_cursor_execute", record)

    # A car without a Stammnummer and an id naming no record are absent.
    assert found == {with_one: "900911003", with_another: "900911004"}
    assert nothing_asked == {}
    assert len(statements) == 1, "\n".join(statements)
