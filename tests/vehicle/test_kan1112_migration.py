"""KAN-1112's vehicle revisions, run for real on a throwaway Postgres database over cars from before:
the fill writes what `list_values` works out (its SQL is a copy of it, written out), a row the release
before inserts meanwhile is worked out live, and both ways can be gone twice."""

import datetime as dt
import os
import uuid

import pytest
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.core.uuid7 import uuid7
from app.vehicle.models.catalogue import Brand, ModelGroup, ModelVariant
from app.vehicle.models.group_vehicle import LIST_VALUES, NEVER_WORKED_OUT, GroupVehicle
from app.vehicle.models.plate import VehiclePlate
from app.vehicle.models.vehicle_history import OdometerSource, VehicleOdometerReading
from app.vehicle.models.vehicle_mdm import CatalogueMatchStatus, VehicleIdentifierKind, VehicleMdm, VehicleStatus
from app.vehicle.services.list_values import refresh_list_rows, stale_list_rows
from app.vehicle.services.plate import swiss_today
from tests.migration_support import migrated_copy, run_alembic
from tests.vin_support import unique_vin

_BEFORE = "7d3f1b9a4c62"  # the vehicle head before KAN-1112

pytestmark = pytest.mark.skipif(not os.environ.get("DMS_TEST_DATABASE_URL"), reason="Postgres-only (ADR-011)")

OURS, THEIRS = uuid.uuid4(), uuid.uuid4()


def _know(session: Session, group_id: uuid.UUID, vehicle_id: uuid.UUID) -> None:
    """A row as the release before writes it: it knows none of the new columns."""

    session.execute(
        text(
            "INSERT INTO vehicle_group_vehicle (id, group_id, vehicle_id, known_since) "
            "VALUES (:id, :group_id, :vehicle_id, now())"
        ),
        {"id": uuid7(), "group_id": group_id, "vehicle_id": vehicle_id},
    )


def _car(session: Session, number: int, **values) -> VehicleMdm:
    car = VehicleMdm(
        vin=unique_vin(), vehicle_number=f"F-11120{number}", identifier_kind=VehicleIdentifierKind.VIN,
        catalogue_match_status=CatalogueMatchStatus.UNVERIFIED, vehicle_status=VehicleStatus.ACTIVE, **values,
    )
    session.add(car)
    session.flush()
    return car


def _cars_from_before(session: Session) -> tuple[VehicleMdm, VehicleMdm]:
    today = swiss_today()
    brand = Brand(code="skoda", display_name="Škoda")
    session.add(brand)
    session.flush()
    group = ModelGroup(brand_id=brand.id, name="Octavia")
    session.add(group)
    session.flush()
    variant = ModelVariant(model_group_id=group.id, name="1.5 TSI", model_year_from=2020)
    session.add(variant)
    session.flush()
    full = _car(
        session, 1, catalogue_variant_id=variant.id, stammnummer="683535588", first_registration_date=dt.date(2021, 5, 4),
        ausstattung_codes=["b12", "A01", None], extras=["Ärmel", "Navi\x1fPlus", "x" * 300], eigenschaften=[],
        provider_ausstattung={"de": "Leder", "fr": "Cuir"},
    )
    bare = _car(session, 2)
    now = utcnow()
    for value, days_ago in ((50_000, 10), (90_000, 400)):
        session.add(VehicleOdometerReading(
            vehicle_id=full.id, value=value, reading_date=today - dt.timedelta(days=days_ago),
            source=OdometerSource.MANUAL, implausible=False, recording_tenant_id=uuid.uuid4(),
        ))
    for car, group_id, plate, start, end in (
        (full, OURS, "ZH 1", -900, -500), (full, OURS, "ZH 2", -400, 0), (full, OURS, "ZH 3", 5, None),
        (full, THEIRS, "BE 9", -30, None), (bare, OURS, "ZH 7", -3, None),
    ):
        session.add(VehiclePlate(
            group_id=group_id, vehicle_id=car.id, plate=plate, canton=plate[:2],
            valid_from=today + dt.timedelta(days=start), valid_to=None if end is None else today + dt.timedelta(days=end),
            is_interchangeable=False, recording_tenant_id=uuid.uuid4(), created_at=now, updated_at=now,
        ))
    session.flush()
    for car, group_id in ((full, OURS), (full, THEIRS), (bare, OURS)):
        _know(session, group_id, car.id)
    session.commit()
    return full, bare


def _values(session: Session, car_id: uuid.UUID, group_id: uuid.UUID, *names: str) -> tuple:
    return tuple(session.execute(
        select(*(getattr(GroupVehicle, name) for name in names)).where(
            GroupVehicle.vehicle_id == car_id, GroupVehicle.group_id == group_id
        )
    ).one())


def test_the_fill_says_what_the_list_values_say_and_can_run_twice():
    with migrated_copy() as url:
        engine = create_engine(url)
        try:
            run_alembic(url, "downgrade", f"vehicle@{_BEFORE}").expect_ok()
            columns = {column["name"] for column in inspect(engine).get_columns("vehicle_group_vehicle")}
            assert columns == {"id", "group_id", "vehicle_id", "known_since"}
            with Session(engine, expire_on_commit=False) as session:
                full, bare = _cars_from_before(session)

            for _again in range(2):
                run_alembic(url, "upgrade", "vehicle@head").expect_ok()
                with Session(engine) as session:
                    assert stale_list_rows(session) == []
                    assert refresh_list_rows(session, [full.id, bare.id]) == 0
                    assert _values(session, full.id, OURS, "grid_make", "grid_model", "grid_variant", "grid_mileage") == (
                        "Škoda", "Octavia", "1.5 TSI", 50_000,
                    )
                    tomorrow = swiss_today() + dt.timedelta(days=1)
                    assert _values(session, full.id, OURS, "grid_plate", "refresh_due_on") == ("ZH 2", tomorrow)
                    assert _values(session, full.id, THEIRS, "grid_plate", "refresh_due_on") == ("BE 9", None)
                    assert _values(session, bare.id, OURS, "grid_plate", "grid_make", "extras_search") == ("ZH 7", None, None)
                    assert _values(session, full.id, OURS, "grid_ausstattung_codes_sort", "grid_extras_sort") == ("A01", "Ärmel")
                    assert _values(session, full.id, OURS, "provider_ausstattung_search") == ("\x1fcuir\x1fleder\x1f",)
                run_alembic(url, "downgrade", f"vehicle@{_BEFORE}").expect_ok()
        finally:
            engine.dispose()


def test_a_row_the_release_before_inserts_is_due_at_once():
    with migrated_copy() as url:
        engine = create_engine(url)
        try:
            with Session(engine) as session:
                car = _car(session, 3)
                _know(session, OURS, car.id)
                session.commit()

                *values, due = _values(session, car.id, OURS, *(name for name in LIST_VALUES if name != "refresh_due_on"), "refresh_due_on")
                assert (set(values), due) == ({None}, NEVER_WORKED_OUT)
                assert stale_list_rows(session) == [car.id]
        finally:
            engine.dispose()
