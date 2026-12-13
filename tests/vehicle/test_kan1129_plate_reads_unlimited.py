"""KAN-1129 (Anto, 2026-12-11, superseding ADR-085): a Kontrollschild is no restricted
information. A user reads the plates of as many cars as they open — the Plates tab, a
resolved search hit and the shared lookup alike — with no per-user limit, and reading a
plate goes into no audit log. Tenant isolation stays: another group's register is never
read (`test_vehicle_plate_recording.py::test_another_group_neither_sees_nor_moves_our_plate`).
"""

import datetime as dt
import uuid

from sqlalchemy import select

from app.core.audit_model import AuditEvent
from app.core.auth import create_access_token
from app.vehicle.services.vehicle_mdm import create_vehicle_mdm
from tests.plate_support import seed_plate

# The limit ADR-085 set by default was 60 distinct cars an hour: one more than that.
CARS = 61
TENANT = uuid.uuid4()
GROUP = uuid.uuid4()
# The audit rows the removed guard wrote (`plate_read`, `plate_read_refused`, `plate_read_in_house`).
FORMER_PLATE_READ_ENTITY_TYPE = "vehicle_plate_history"


def _vin(index: int) -> str:
    # 17 characters, no I, O or Q: «WVWZZZ1JZ» + eight digits.
    return f"WVWZZZ1JZ{index:08d}"


def _headers(user: uuid.UUID) -> dict[str, str]:
    token = create_access_token(
        user_id=user, tenant_id=TENANT, group_id=GROUP, roles=frozenset(), is_dealer_manager=True,
    )
    return {"Authorization": f"Bearer {token}"}


def _seed(db_session) -> list:
    cars = []
    for index in range(CARS):
        car = create_vehicle_mdm(db_session, vin=_vin(index), catalogue_variant_id=None)
        seed_plate(
            db_session, vehicle_id=car.id, group_id=GROUP, plate=f"ZH {20000 + index}",
            valid_from=dt.date(2020, 1, 1), recording_tenant_id=TENANT,
        )
        cars.append(car)
    db_session.commit()
    return cars


def _audit_rows_of(db_session, user: uuid.UUID) -> list[AuditEvent]:
    db_session.expire_all()
    return list(db_session.scalars(select(AuditEvent).where(AuditEvent.actor_id == user)).all())


def test_a_user_reads_the_plates_of_more_cars_than_the_old_limit_and_nothing_is_audited(client, db_session):
    cars = _seed(db_session)
    user = uuid.uuid4()
    headers = _headers(user)

    for index, car in enumerate(cars):
        tab = client.get(f"/v1/vehicle-mdm/{car.id}/plates", headers=headers)
        assert tab.status_code == 200, (index, tab.text)
        assert [row["plate"] for row in tab.json()] == [f"ZH {20000 + index}"]

    assert _audit_rows_of(db_session, user) == []
    assert db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_type == FORMER_PLATE_READ_ENTITY_TYPE)
    ).all() == []


def test_every_search_hit_and_lookup_names_its_plate_past_the_old_limit(client, db_session):
    cars = _seed(db_session)
    user = uuid.uuid4()
    headers = _headers(user)

    for index, car in enumerate(cars):
        hit = client.get("/v1/vehicle-mdm/search", params={"q": car.vin}, headers=headers).json()["resolved"]
        assert (hit["id"], hit["currentPlate"]) == (str(car.id), f"ZH {20000 + index}")
        assert "currentPlateWithheld" not in hit
        lookup = client.get("/v1/vehicle-mdm/lookup", params={"vin": car.vin}, headers=headers)
        assert lookup.status_code == 200, lookup.text
        assert lookup.json()["currentPlate"] == f"ZH {20000 + index}"

    assert _audit_rows_of(db_session, user) == []
