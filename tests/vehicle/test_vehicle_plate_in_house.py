"""KAN-814 part 4a (ADR-085 amended, Anto, 2026-11-30): `vehicle.public.current_plates_in_house`
— the current plate of each car the workshop names as in the house, audited per car as
`plate_read_in_house`, never counted toward the per-user limit; with `matching`, only the
plates that contain it are read out."""

import datetime as dt
import uuid

import pytest
from sqlalchemy import select

from app.core.audit_model import AuditEvent
from app.core.config import get_settings
from app.vehicle import public as vehicle
from app.vehicle.services import plate_read_guard
from app.vehicle.services.plate import swiss_today
from app.vehicle.services.plate_read_guard import ACTION_PLATE_READ_IN_HOUSE, PLATE_READ_ENTITY_TYPE
from app.vehicle.services.vehicle_mdm import create_vehicle_mdm
from tests.plate_support import seed_plate
from tests.postgres_only import NEEDS_ITS_OWN_CONNECTION
from tests.vin_support import unique_vin

GROUP = uuid.uuid4()
TENANT = uuid.uuid4()
ACTOR = uuid.uuid4()


def _car(db, plate: str | None = None, **plate_args) -> uuid.UUID:
    car = create_vehicle_mdm(db, vin=unique_vin(), catalogue_variant_id=None)
    if plate is not None:
        seed_plate(db, vehicle_id=car.id, group_id=plate_args.pop("group_id", GROUP), plate=plate,
                   recording_tenant_id=TENANT, **plate_args)
    db.commit()
    return car.id


def _read(db, cars, matching=None) -> dict[uuid.UUID, str]:
    return vehicle.current_plates_in_house(
        db, actor_id=ACTOR, tenant_id=TENANT, group_id=GROUP, vehicle_ids=cars, matching=matching
    )


def _audited(db) -> list[AuditEvent]:
    db.expire_all()
    return list(db.scalars(select(AuditEvent).where(AuditEvent.entity_type == PLATE_READ_ENTITY_TYPE)))


def test_the_current_plate_in_its_one_spelling_and_one_audit_row_per_car(db_session):
    car = _car(db_session, "VD 498605")
    assert _read(db_session, [car, car]) == {car: "VD 498605"}
    (row,) = _audited(db_session)
    assert (row.action, row.entity_id, row.actor_id, row.tenant_id, row.reason) == (
        ACTION_PLATE_READ_IN_HOUSE, car, ACTOR, TENANT, "workshop_in_house",
    )


def test_an_ended_plate_another_groups_plate_and_no_plate_read_nothing(db_session):
    ended = _car(db_session, "VD 1", valid_to=swiss_today() - dt.timedelta(days=2))
    elsewhere = _car(db_session, "VD 2", group_id=uuid.uuid4())
    bare = _car(db_session)
    assert _read(db_session, [ended, elsewhere, bare]) == {}
    assert _audited(db_session) == []


def test_matching_reads_out_only_the_plates_that_contain_it(db_session):
    found = _car(db_session, "VD 498605")
    other = _car(db_session, "VD 358352")
    assert _read(db_session, [found, other], matching="vd 49 86") == {found: "VD 498605"}
    (row,) = _audited(db_session)
    assert (row.entity_id, row.reason) == (found, "workshop_search")


def test_in_house_reads_never_count_toward_the_limit(db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "plate_read_limit", 1)
    cars = [_car(db_session, f"VD {100 + index}") for index in range(3)]
    assert len(_read(db_session, cars)) == 3
    # A counted read (the Plates tab's kind) of a fourth car is still the first of the window.
    fourth = _car(db_session, "VD 200")
    assert plate_read_guard.may_name_plate_holders(
        db_session, actor_id=ACTOR, tenant_id=TENANT, vehicle_ids=[fourth], purpose="test"
    )


@pytest.mark.parametrize("matching", [None, "VD"])
def test_an_empty_list_reads_nothing(db_session, matching):
    assert _read(db_session, [], matching) == {}


def test_searched_records_the_search_as_the_purpose(db_session):
    car = _car(db_session, "VD 498605")
    vehicle.current_plates_in_house(
        db_session, actor_id=ACTOR, tenant_id=TENANT, group_id=GROUP, vehicle_ids=[car], searched=True
    )
    (row,) = _audited(db_session)
    assert row.reason == "workshop_search"


# KAN-887: the read commits its audit rows on a session of its own, which on the SQLite lane
# shares the caller's one in-memory connection (StaticPool), so that commit commits the caller's
# flushed work too. On Postgres each session has its own connection, and the test holds.
@NEEDS_ITS_OWN_CONNECTION
def test_the_callers_pending_work_is_neither_committed_nor_lost(db_session):
    """The audit rows commit on Vehicle's own session: the caller's session keeps its work
    pending, to commit or roll back as it chooses (ADR-047)."""

    car = _car(db_session, "VD 498605")
    pending = AuditEvent(entity_type="caller_work", entity_id=car, tenant_id=TENANT, action="pending", actor_id=ACTOR)
    db_session.add(pending)
    db_session.flush()
    assert _read(db_session, [car]) == {car: "VD 498605"}
    db_session.rollback()
    assert db_session.scalars(select(AuditEvent).where(AuditEvent.entity_type == "caller_work")).all() == []
    (row,) = _audited(db_session)
    assert row.entity_id == car


def test_a_car_with_two_current_plates_shows_and_matches_only_its_newest(db_session):
    car = _car(db_session, "VD 111111", valid_from=dt.date(2020, 1, 1))
    seed_plate(db_session, vehicle_id=car, group_id=GROUP, plate="VD 222222", valid_from=dt.date(2024, 1, 1),
               recording_tenant_id=TENANT)
    db_session.commit()
    assert _read(db_session, [car]) == {car: "VD 222222"}
    assert _read(db_session, [car], matching="111111") == {}
    assert len(_audited(db_session)) == 1
