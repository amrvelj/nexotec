"""KAN-1129 PR-4a (ADR-361, Anto 2026-12-11: plates are shown wherever a car is): the Vehicle 360's
read of one car (`GET`, `PATCH /v1/vehicle-mdm/{id}`) carries `currentPlate` — the Kontrollschild
current on the Swiss day in the caller's group's register, the newest of two, or null — for the
header. Another group's plate on the same car is never read (KAN-467); an ended plate is no
longer current."""

import datetime as dt
import uuid

import pytest

from app.core.auth import create_access_token
from app.vehicle.models.plate import VehiclePlate
from app.vehicle.services.vehicle_mdm import create_vehicle_mdm
from tests.swiss_day_support import FROZEN_INSTANT, freeze_swiss_clock

OUR_BETRIEB, OUR_GROUP = uuid.uuid4(), uuid.uuid4()
THEIR_BETRIEB, THEIR_GROUP = uuid.uuid4(), uuid.uuid4()
TODAY = FROZEN_INSTANT.date()


@pytest.fixture(autouse=True)
def _the_swiss_day_stands_still(monkeypatch):
    assert freeze_swiss_clock(monkeypatch) == TODAY


def _headers(*, tenant=OUR_BETRIEB, group=OUR_GROUP, **extra) -> dict[str, str]:
    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=tenant, group_id=group, roles=frozenset(), is_dealer_manager=True,
    )
    return {"Authorization": f"Bearer {token}", **extra}


def _plate(db_session, car, plate, *, group=OUR_GROUP, valid_from=TODAY, valid_to=None):
    canton = plate.split()[0]
    db_session.add(VehiclePlate(
        group_id=group, vehicle_id=car.id, plate=plate, canton=canton, valid_from=valid_from, valid_to=valid_to,
        is_interchangeable=False, recording_tenant_id=OUR_BETRIEB if group == OUR_GROUP else THEIR_BETRIEB,
    ))
    db_session.commit()


def test_the_header_reads_the_current_plate_of_the_callers_group(client, db_session):
    car = create_vehicle_mdm(db_session, vin="WVWZZZ1JZXW000001", catalogue_variant_id=None)
    db_session.commit()
    _plate(db_session, car, "BE 4711", valid_from=TODAY - dt.timedelta(days=400), valid_to=TODAY - dt.timedelta(days=1))
    _plate(db_session, car, "ZH 123456", valid_from=TODAY - dt.timedelta(days=30))
    _plate(db_session, car, "GE 999", group=THEIR_GROUP)

    ours = client.get(f"/v1/vehicle-mdm/{car.id}", headers=_headers())
    assert ours.status_code == 200, ours.text
    assert ours.json()["currentPlate"] == "ZH 123456"  # the ended BE 4711 is not current

    theirs = client.get(f"/v1/vehicle-mdm/{car.id}", headers=_headers(tenant=THEIR_BETRIEB, group=THEIR_GROUP))
    assert theirs.json()["currentPlate"] == "GE 999"  # each group reads its own register only


def test_a_car_without_a_current_plate_reads_null_and_a_patch_answers_it_too(client, db_session):
    car = create_vehicle_mdm(db_session, vin="ZAR94000007123456", catalogue_variant_id=None)
    db_session.commit()
    _plate(db_session, car, "GE 999", group=THEIR_GROUP)
    _plate(db_session, car, "VD 1", valid_from=TODAY + dt.timedelta(days=5))  # planned, not yet current

    read = client.get(f"/v1/vehicle-mdm/{car.id}", headers=_headers())
    assert read.json()["currentPlate"] is None

    _plate(db_session, car, "VD 498605", valid_from=TODAY)
    patched = client.patch(
        f"/v1/vehicle-mdm/{car.id}", json={"stammnummer": "123456789"},
        headers=_headers(**{"If-Match": str(read.json()["version"])}),
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["currentPlate"] == "VD 498605"
