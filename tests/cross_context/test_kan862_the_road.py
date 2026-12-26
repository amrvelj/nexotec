"""KAN-862 criterion 6 (ADR-242; ruling 185): the road end to end, through the API and the real worker.

A Betrieb with no vehicle-data connection types the car — brand, model, type and its plate — in the
configurator's «find the car» step; the desk opens a workshop order on it, the customer says yes, the work
is booked in the planner, the car is received («Fahrzeug ist da»). Before its VIN the technician's
«Fertig» (`POST /technician/positions/{id}/done`, the only «done» the code has, standing for the desk's
«Erledigt melden» of criterion 5) and clock are refused, and so is «Rechnungsbereit». The desk enters the
VIN («VIN eintragen»): the car gets its record in Vehicles, the planner's booking and the arrival's
mileage follow it there, and the clock starts.

Every fact along the road is delivered by the worker's own registry (`app.worker.register_handlers`
through `poll_once`), so a consumer missing from the worker, or failing on the road, fails this test —
not only a handler called by hand. The assertions span aftersales, vehicle and planning, hence
`tests/cross_context/` (KAN-637).
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.auth import AccessRole
from app.core.outbox_model import OutboxMessage, OutboxStatus
from app.core.outbox_transport import InProcessTransport
from app.core.outbox_worker import poll_once
from app.planning.models.booking import Booking
from app.vehicle.models.configuration import VehicleConfiguration
from app.vehicle.models.vehicle_history import VehicleOdometerReading
from app.vehicle.models.vehicle_mdm import VehicleMdm
from app.worker import register_handlers
from tests.aftersales.planner_support import make_planner
from tests.aftersales.service_order_support import (
    create_order,
    headers,
    labour_by_time,
    make_betrieb,
    make_car_before_vin,
    make_contact,
    make_vehicle,
)
from tests.configuration_test_support import MANUAL_CODED_JSON, seed_manual_coded_lists
from tests.identity_support import create_user
from tests.plate_support import seed_plate
from tests.vin_support import unique_vin

PLATE = "ZH 862 900"
MILEAGE = 87_400


@pytest.fixture()
def betrieb(client, db_session):
    return make_betrieb(client, db_session)


def _ok(response, status: int = 200) -> dict:
    assert response.status_code == status, response.text
    return response.json()


def _refused(response, status: int, reason: str) -> None:
    assert response.status_code == status, response.text
    assert response.json()["error"]["details"]["reason"] == reason


def _deliver(engine, db_session) -> None:
    """What `python -m app.worker` does: every pending fact to every consumer the worker registers.
    Nothing may be retried or dead-lettered on the road."""

    transport = InProcessTransport(sessionmaker(bind=engine, autoflush=False, expire_on_commit=False))
    register_handlers(transport)
    while (result := poll_once(db_session, transport)).claimed:
        assert (result.retried, result.dead) == (0, 0), db_session.scalars(
            select(OutboxMessage.last_error).where(OutboxMessage.status != OutboxStatus.PUBLISHED)
        ).all()
    db_session.expire_all()


def _booking(db_session, job_id: str) -> Booking:
    db_session.expire_all()
    return db_session.scalars(select(Booking).where(Booking.job_id == uuid.UUID(job_id))).one()


def test_the_road_from_the_plate_to_the_running_clock(client, db_session, engine, betrieb):
    desk = headers(betrieb)
    seed_manual_coded_lists(db_session)
    db_session.commit()

    # 1. Order by plate and model: no vehicle-data connection, so the car is typed (Anto, 2026-12-03).
    assert _ok(client.get("/v1/service-orders/car-before-vin", headers=desk)) == {"typedCarAllowed": True}
    configuration = _ok(
        client.post(
            "/v1/configurations",
            headers=desk,
            json={
                "source": "manual",
                "mode": "record",
                "matchMethod": "manual",
                **MANUAL_CODED_JSON,
                "brandDisplayName": "Subaru",
                "modelGroupName": "Justy",
                "variantName": "G3X",
            },
        ),
        201,
    )
    # D2's required «Kontrollschild» is the host's: PATCHed onto the configuration before the order.
    configuration = _ok(
        client.patch(
            f"/v1/configurations/{configuration['id']}",
            json={"licencePlate": PLATE},
            headers={**desk, "If-Match": str(configuration["version"])},
        )
    )
    contact = make_contact(db_session, betrieb)
    order = _ok(
        client.post(
            "/v1/service-orders",
            headers=desk,
            json={
                "locationId": str(betrieb.location_id),
                "contactId": str(contact.id),
                "vehicleConfigurationId": configuration["id"],
            },
        ),
        201,
    )
    assert (order["vehicleId"], order["vinMissing"]) == (None, True)
    assert order["vehicleLabel"] == f"{PLATE} · Subaru Justy G3X"

    order = _ok(
        client.post(
            f"/v1/service-orders/{order['id']}/jobs",
            json={"name": "Service"},
            headers=headers(betrieb, if_match=order["version"]),
        ),
        201,
    )
    job_id = order["jobs"][0]["id"]
    order = _ok(
        client.post(
            f"/v1/service-orders/{order['id']}/jobs/{job_id}/positions",
            json=labour_by_time(betrieb, "1.5"),
            headers=headers(betrieb, if_match=order["version"]),
        ),
        201,
    )
    position_id = order["jobs"][0]["positions"][0]["id"]
    order = _ok(
        client.post(
            f"/v1/service-orders/{order['id']}/answers",
            json={"channel": "desk", "jobs": [{"jobId": job_id, "result": "accepted"}]},
            headers=headers(betrieb, if_match=order["version"]),
        ),
        201,
    )

    # 2. Booked in the planner: before its VIN the booking carries the configuration as its car.
    planner = make_planner(client, db_session, betrieb)
    day = dt.datetime.now(dt.UTC).date() + dt.timedelta(days=1)
    order = _ok(
        client.post(
            f"/v1/service-orders/{order['id']}/jobs/{job_id}/bookings",
            json={
                "workplaceId": str(planner.lift_1),
                "personIds": [str(planner.lea)],
                "startsAt": dt.datetime.combine(day, dt.time(8), tzinfo=dt.UTC).isoformat(),
                "endsAt": dt.datetime.combine(day, dt.time(10), tzinfo=dt.UTC).isoformat(),
                "confirmedWarnings": [],
            },
            headers=headers(betrieb, if_match=order["version"]),
        ),
        201,
    )
    assert _booking(db_session, job_id).vehicle_id == uuid.UUID(configuration["id"])

    # 3. Received without its VIN; the worker delivers what happened so far (Vehicle stamps the
    #    configuration taken; the arrival's mileage has no record to reach yet).
    order = _ok(
        client.post(
            f"/v1/service-orders/{order['id']}/arrival",
            json={"mileage": MILEAGE},
            headers=headers(betrieb, if_match=order["version"]),
        ),
        201,
    )
    _deliver(engine, db_session)
    stamped = db_session.get(VehicleConfiguration, uuid.UUID(configuration["id"]))
    assert stamped.first_taken_at is not None
    assert stamped.vehicle_id is None

    # 4. Nothing done or billed before the VIN (ADR-242 (5)).
    tech = uuid.UUID(
        create_user(
            client,
            str(betrieb.id),
            firstName="Marco",
            lastName="Mechaniker",
            role="technician",
            accessRoles=["technician"],
            isDealerManager=False,
        )["id"]
    )
    phone = headers(betrieb, AccessRole.TECHNICIAN, user_id=tech)
    [card] = _ok(client.get("/v1/technician/jobs", params={"q": PLATE[-3:]}, headers=phone))
    assert (card["jobId"], card["plate"], card["vehicleId"]) == (job_id, PLATE, None)
    _refused(
        client.post(
            f"/v1/technician/positions/{position_id}/done",
            json={},
            headers={**phone, "If-Match": str(order["version"])},
        ),
        409,
        "service_order_vin_missing",
    )
    _refused(
        client.post(f"/v1/technician/positions/{position_id}/clock", json={}, headers=phone),
        409,
        "service_order_vin_missing",
    )
    billing = _ok(client.get(f"/v1/service-orders/{order['id']}/billing", headers=desk))
    assert billing["stops"][0]["reason"] == "service_order_billing_vin_missing"
    ready = client.post(
        f"/v1/service-orders/{order['id']}/ready-for-billing",
        json={},
        headers=headers(betrieb, if_match=billing["version"]),
    )
    _refused(ready, 409, "service_order_not_ready_for_billing")
    # The work is not done either: the refusal is pinned to the VIN by its own stops.
    assert "service_order_billing_vin_missing" in {stop["reason"] for stop in ready.json()["error"]["details"]["stops"]}

    # 5. «VIN eintragen»: the car has no other order, so the list shown is empty.
    assert _ok(client.get(f"/v1/service-orders/{order['id']}/vin/other-orders", headers=desk)) == []
    vin = unique_vin()
    order = _ok(
        client.post(
            f"/v1/service-orders/{order['id']}/vin",
            json={"vin": vin, "shownOrderIds": []},
            headers=headers(betrieb, if_match=order["version"]),
        )
    )
    record = db_session.scalars(select(VehicleMdm).where(VehicleMdm.vin == vin)).one()
    assert (order["vehicleId"], order["vinMissing"]) == (str(record.id), False)
    assert order["stay"]["id"] is not None

    # 5b. KAN-942: the typed plate entered the group's register with the record, so the car keeps its name by
    #     the plate in D1 and D3 and on the phone, and is found by the same plate; its VIN finds it as well.
    [registered] = _ok(client.get(f"/v1/vehicle-mdm/{record.id}/plates", headers=desk))
    assert (registered["plate"], registered["canton"], registered["validTo"]) == ("ZH 862900", "ZH", None)
    assert registered["source"] == "workshop_before_vin"
    assert order["vehicleLabel"] == "ZH 862900 · Subaru Justy G3X"
    assert (order["vehiclePlate"], order["vehicleVin"]) == ("ZH 862900", vin)
    for typed in (PLATE, "zh862900", vin, vin[-6:]):
        found = _ok(client.get("/v1/service-orders", params={"q": typed}, headers=desk))["items"]
        assert [(row["id"], row["vehicleLabel"]) for row in found] == [(order["id"], order["vehicleLabel"])], typed
    [card] = _ok(client.get("/v1/technician/jobs", params={"q": PLATE}, headers=phone))
    assert (card["jobId"], card["plate"], card["vehicleId"]) == (job_id, "ZH 862900", str(record.id))
    assert card["vehicleLabel"] == order["vehicleLabel"]
    job = _ok(client.get(f"/v1/technician/jobs/{job_id}", headers=phone))
    assert (job["plate"], job["vehicleLabel"], job["vehicleVin"]) == ("ZH 862900", order["vehicleLabel"], vin)

    # The worker carries the VIN on: the booking moves to the record, the arrival's mileage reaches it.
    _deliver(engine, db_session)
    assert _booking(db_session, job_id).vehicle_id == record.id
    [reading] = db_session.scalars(select(VehicleOdometerReading).where(VehicleOdometerReading.vehicle_id == record.id))
    assert reading.value == MILEAGE

    # 6. The clock starts; «Fertig» and «Rechnungsbereit» no longer stop at the VIN.
    _ok(client.post(f"/v1/technician/positions/{position_id}/clock", json={}, headers=phone), 201)
    order = _ok(client.get(f"/v1/service-orders/{order['id']}", headers=desk))
    done = _ok(
        client.post(
            f"/v1/technician/positions/{position_id}/done",
            json={},
            headers={**phone, "If-Match": str(order["version"])},
        )
    )
    [position] = [p for p in done["job"]["positions"] if p["id"] == position_id]
    assert (position["state"], done["colleaguesEnded"]) == ("done", [])
    billing = _ok(client.get(f"/v1/service-orders/{order['id']}/billing", headers=desk))
    assert "service_order_billing_vin_missing" not in {stop["reason"] for stop in billing["stops"]}
    _deliver(engine, db_session)


def test_a_new_car_on_a_known_cars_plate_takes_the_plate_and_the_name_with_it(client, db_session, engine, betrieb):
    """KAN-942 (Anto, 2026-12-24): «Neuer Auftrag» says «Nein, neues Fahrzeug» about a plate the register
    knows on another car. The worker ends it there, the older order of that car loses it from its name, and
    the new car carries it before and after its VIN."""

    desk = headers(betrieb)
    contact = make_contact(db_session, betrieb)
    known_id = make_vehicle(db_session)
    held = seed_plate(db_session, vehicle_id=known_id, group_id=betrieb.group_id, plate="ZH 862900")
    older = _ok(create_order(client, betrieb, contact.id, known_id), 201)
    assert older["vehicleLabel"].startswith("ZH 862900 · ")

    [car] = _ok(client.get("/v1/service-orders/known-cars", params={"plate": PLATE}, headers=desk))
    new_car = str(make_car_before_vin(db_session, betrieb, plate=PLATE))
    unanswered = create_order(client, betrieb, contact.id, None, vehicleConfigurationId=new_car)
    _refused(unanswered, 409, "plate_current_on_other_vehicle")
    answer = [{"plateId": car["plateId"], "version": car["version"]}]
    order = _ok(
        create_order(client, betrieb, contact.id, None, vehicleConfigurationId=new_car, plateMoveFrom=answer), 201
    )
    _deliver(engine, db_session)

    db_session.refresh(held)
    assert held.valid_to is not None
    assert _ok(client.get(f"/v1/service-orders/{older['id']}", headers=desk))["vehicleLabel"] != older["vehicleLabel"]

    order = _ok(
        client.post(
            f"/v1/service-orders/{order['id']}/vin",
            json={"vin": unique_vin()},
            headers=headers(betrieb, if_match=order["version"]),
        )
    )
    _deliver(engine, db_session)
    found = _ok(client.get("/v1/service-orders", params={"q": PLATE}, headers=desk))["items"]
    assert [row["id"] for row in found] == [order["id"]]
    assert found[0]["vehicleLabel"].startswith("ZH 862900 · ")
