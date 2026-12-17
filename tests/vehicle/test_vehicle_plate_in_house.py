"""KAN-814 part 4a: `vehicle.public.current_plates` (was `current_plates_in_house`) — the current plate of each car the
workshop names, in the caller's group's register. Since KAN-1129 (Anto, 2026-12-11, superseding
ADR-085) a plain read on the caller's session: neither limited nor audited."""

import datetime as dt
import uuid

from sqlalchemy import select

from app.core.audit_model import AuditEvent
from app.vehicle import public as vehicle
from app.vehicle.services.plate import swiss_today
from app.vehicle.services.vehicle_mdm import create_vehicle_mdm
from tests.plate_support import seed_plate
from tests.vin_support import unique_vin

GROUP = uuid.uuid4()
TENANT = uuid.uuid4()


def _car(db, plate: str | None = None, **plate_args) -> uuid.UUID:
    car = create_vehicle_mdm(db, vin=unique_vin(), catalogue_variant_id=None)
    if plate is not None:
        seed_plate(db, vehicle_id=car.id, group_id=plate_args.pop("group_id", GROUP), plate=plate,
                   recording_tenant_id=TENANT, **plate_args)
    db.commit()
    return car.id


def _read(db, cars) -> dict[uuid.UUID, str]:
    return vehicle.current_plates(db, group_id=GROUP, vehicle_ids=cars)


def _audit_rows(db) -> int:
    db.expire_all()
    return len(db.scalars(select(AuditEvent)).all())


def test_the_current_plate_in_its_one_spelling_once_per_car_and_no_audit_row(db_session):
    car = _car(db_session, "VD 498605")
    before = _audit_rows(db_session)
    assert _read(db_session, [car, car]) == {car: "VD 498605"}
    assert _audit_rows(db_session) == before


def test_an_ended_plate_another_groups_plate_and_no_plate_read_nothing(db_session):
    ended = _car(db_session, "VD 1", valid_to=swiss_today() - dt.timedelta(days=2))
    elsewhere = _car(db_session, "VD 2", group_id=uuid.uuid4())
    bare = _car(db_session)
    assert _read(db_session, [ended, elsewhere, bare]) == {}


def test_an_empty_list_reads_nothing(db_session):
    assert _read(db_session, []) == {}


def test_the_callers_pending_work_stays_the_callers(db_session):
    """A plain read: it neither commits the caller's flushed work nor loses it (ADR-047)."""

    car = _car(db_session, "VD 498605")
    pending = AuditEvent(entity_type="caller_work", entity_id=car, tenant_id=TENANT, action="pending")
    db_session.add(pending)
    db_session.flush()
    assert _read(db_session, [car]) == {car: "VD 498605"}
    assert db_session.scalars(select(AuditEvent).where(AuditEvent.entity_type == "caller_work")).all() == [pending]
    db_session.rollback()
    assert db_session.scalars(select(AuditEvent).where(AuditEvent.entity_type == "caller_work")).all() == []


def test_a_car_with_two_current_plates_shows_only_its_newest(db_session):
    car = _car(db_session, "VD 111111", valid_from=dt.date(2020, 1, 1))
    seed_plate(db_session, vehicle_id=car, group_id=GROUP, plate="VD 222222", valid_from=dt.date(2024, 1, 1),
               recording_tenant_id=TENANT)
    db_session.commit()
    assert _read(db_session, [car]) == {car: "VD 222222"}


def test_the_billing_package_reads_the_one_cars_current_plate(db_session):
    car = _car(db_session, "VD 964001")
    bare = _car(db_session)
    assert vehicle.current_plate_for_billing_package(db_session, group_id=GROUP, vehicle_id=car) == "VD 964001"
    assert vehicle.current_plate_for_billing_package(db_session, group_id=GROUP, vehicle_id=bare) is None
    assert vehicle.current_plate_for_billing_package(db_session, group_id=uuid.uuid4(), vehicle_id=car) is None
