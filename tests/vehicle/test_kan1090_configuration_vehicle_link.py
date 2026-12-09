"""KAN-1090 — `GET /v1/configurations/vehicle-link?vin=`: the record a configuration carrying a
VIN is linked to on its save, read before the save so the configurator checks a `record`
mileage against that car's readings. The save's own rule (`vehicle_linked_by_vin`), a read that
names no plate (ADR-085: nothing counts against the plate-read limit) and creates no record
(ADR-070); a value that names no record is 404, never 422."""

import uuid

from sqlalchemy import func, select

from app.core.audit_model import AuditEvent
from app.core.auth import AccessRole, create_access_token
from app.vehicle.models.vehicle_mdm import VehicleMdm
from app.vehicle.services import vehicle_mdm as vehicle_mdm_service
from app.vehicle.services.plate_read_guard import PLATE_READ_ENTITY_TYPE
from tests.configuration_test_support import MANUAL_CODED_JSON, seed_manual_coded_lists
from tests.vin_support import unique_vin


def _headers(role: AccessRole = AccessRole.SALES, entitlements: frozenset[str] = frozenset({"sales"}), **extra: str) -> dict:
    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=uuid.uuid4(), group_id=uuid.uuid4(),
        roles=frozenset({role}), is_dealer_manager=False, entitlements=entitlements,
    )
    return {"Authorization": f"Bearer {token}", **extra}


def _vehicle(db_session, vin: str) -> VehicleMdm:
    vehicle = vehicle_mdm_service.create_vehicle_mdm(db_session, vin=vin, catalogue_variant_id=None)
    db_session.commit()
    return vehicle


def _link(client, vin: str, headers: dict | None = None):
    return client.get("/v1/configurations/vehicle-link", params={"vin": vin}, headers=headers or _headers())


def _count(db_session, model, *where) -> int:
    return db_session.scalar(select(func.count()).select_from(model).where(*where)) or 0


def test_a_vin_naming_a_record_answers_that_record_and_no_plate(client, db_session):
    vehicle = _vehicle(db_session, unique_vin())

    r = _link(client, vehicle.vin)

    assert r.status_code == 200, r.text
    assert r.json() == {"vehicleId": str(vehicle.id), "vehicleNumber": vehicle.vehicle_number}
    # Not a plate read: nothing audited against the plate-read limit (ADR-085).
    assert _count(db_session, AuditEvent, AuditEvent.entity_type == PLATE_READ_ENTITY_TYPE) == 0


def test_the_answer_is_the_record_the_save_then_links(client, db_session):
    seed_manual_coded_lists(db_session)
    vehicle = _vehicle(db_session, unique_vin())
    # Typed as a person would: lower case, in groups (FR-V-15).
    typed = f"{vehicle.vin[:5].lower()} {vehicle.vin[5:]}"

    answered = _link(client, typed).json()["vehicleId"]
    created = client.post(
        "/v1/configurations",
        json={"source": "manual", "mode": "record", "matchMethod": "manual", "brandDisplayName": "VW", **MANUAL_CODED_JSON, "vin": typed},
        headers=_headers(**{"Idempotency-Key": str(uuid.uuid4())}),
    )

    assert created.status_code == 201, created.text
    assert created.json()["vehicleId"] == answered


def test_a_merged_duplicates_vin_answers_the_car_it_lives_on(client, db_session):
    survivor = _vehicle(db_session, unique_vin())
    duplicate = _vehicle(db_session, unique_vin())
    db_session.get(VehicleMdm, duplicate.id).merged_into_vehicle_id = survivor.id
    db_session.commit()

    assert _link(client, duplicate.vin).json()["vehicleId"] == str(survivor.id)


def test_a_vin_naming_no_record_is_404_and_creates_none(client, db_session):
    before = _count(db_session, VehicleMdm)

    r = _link(client, unique_vin())

    assert r.status_code == 404
    assert _count(db_session, VehicleMdm) == before


def test_a_value_that_is_no_vin_is_404_never_422(client, db_session):
    # A pre-1981 chassis number never links a record (KAN-353); a malformed value is a read too.
    assert _link(client, "AB12345").status_code == 404
    assert _link(client, "NOT-A-VIN").status_code == 404


def test_the_aftersales_desk_asks_it_as_it_saves_a_record_configuration(client, db_session):
    vehicle = _vehicle(db_session, unique_vin())

    r = _link(client, vehicle.vin, _headers(AccessRole.AFTERSALES, frozenset({"aftersales"})))

    assert r.status_code == 200, r.text
    assert r.json()["vehicleId"] == str(vehicle.id)


def test_a_betrieb_without_sales_or_aftersales_is_404(client, db_session):
    vehicle = _vehicle(db_session, unique_vin())

    assert _link(client, vehicle.vin, _headers(entitlements=frozenset())).status_code == 404
