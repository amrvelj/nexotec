"""KAN-1664: merging two vehicle records (FR-V-12) moves the duplicate's plates under each plate's lock,
taken before the cars' rows as every other writer of a plate takes the two (`plate.lock_plate`,
`list_values.lock_cars`). On Postgres.
"""

from __future__ import annotations

import datetime as dt
import threading
import time
import uuid

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from app.vehicle.models.group_vehicle import GroupVehicle
from app.vehicle.models.plate import VehiclePlate
from app.vehicle.models.vehicle_mdm import VehicleMdm
from app.vehicle.services import plate as plate_service
from app.vehicle.services.group_vehicle import note_group_knows
from app.vehicle.services.merge import merge_vehicle_records
from app.vehicle.services.plate import PlateVersionRef, current_plates, record_plate, swiss_today
from app.vehicle.services.vehicle_mdm import create_vehicle_mdm
from tests.plate_support import seed_plate
from tests.postgres_only import ROW_LOCKS
from tests.race_support import LOCK_WAIT_SECONDS, hold_until_released, wait_until_paused
from tests.vin_support import unique_vin

pytestmark = ROW_LOCKS

PLATE = "ZH 166401"
GROUP = uuid.UUID(int=1664)


def _car(db_session) -> VehicleMdm:
    record = create_vehicle_mdm(db_session, vin=unique_vin(), catalogue_variant_id=None)
    note_group_knows(db_session, group_id=GROUP, vehicle_id=record.id)
    db_session.commit()
    return record


def _merge(session: Session, *, duplicate_id: uuid.UUID, survivor_id: uuid.UUID) -> None:
    duplicate, survivor = session.get(VehicleMdm, duplicate_id), session.get(VehicleMdm, survivor_id)
    merge_vehicle_records(
        session, duplicate_id=duplicate_id, survivor_id=survivor_id, duplicate_version=duplicate.version,
        survivor_version=survivor.version, actor_id=uuid.uuid4(), tenant_id=uuid.uuid4(),
    )


def _done_or_waiting(engine, thread: threading.Thread) -> str:
    """What the merge does while the other writer holds the plate: `waits` for a lock, or is `done`."""

    deadline = time.monotonic() + LOCK_WAIT_SECONDS
    with engine.connect() as conn:
        while time.monotonic() < deadline:
            if not thread.is_alive():
                return "done"
            if conn.execute(text(
                "SELECT count(*) FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid "
                "WHERE NOT l.granted AND l.locktype = 'advisory' AND a.datname = current_database()"
            )).scalar():
                return "waits"
            conn.rollback()
            time.sleep(0.02)
    raise AssertionError("the merge neither finished nor waited for the plate's lock")


@pytest.fixture()
def pair(db_session) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    """(duplicate with the plate, survivor, the car the plate goes to)"""

    duplicate, survivor, taker = _car(db_session), _car(db_session), _car(db_session)
    seed_plate(db_session, vehicle_id=duplicate.id, group_id=GROUP, plate=PLATE)
    return duplicate.id, survivor.id, taker.id


def test_a_plate_moved_in_the_same_second_ends_up_on_one_car(db_session, engine, pair, monkeypatch):
    """The recording has read who carries the plate and pauses before it takes the cars. The merge waits
    for it there, holding neither car: with the cars first the two would wait for each other."""

    duplicate_id, survivor_id, taker_id = pair
    held = db_session.scalars(select(VehiclePlate)).one()
    answered = PlateVersionRef(held.id, held.version)
    db_session.commit()
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    inside, release = threading.Event(), threading.Event()
    errors: list[Exception] = []
    real_lock_cars = plate_service.list_values.lock_cars

    def pausing_lock_cars(db, vehicle_ids):
        if threading.current_thread().name == "register" and not inside.is_set():
            inside.set()
            hold_until_released(release)
        real_lock_cars(db, vehicle_ids)

    monkeypatch.setattr(plate_service.list_values, "lock_cars", pausing_lock_cars)

    def run(work) -> None:
        with factory() as session:
            try:
                work(session)
                session.commit()
            except Exception as exc:  # noqa: BLE001 - told by the assertion below
                session.rollback()
                errors.append(exc)

    def register(session: Session) -> None:
        record_plate(
            session, vehicle_id=taker_id, group_id=GROUP, recording_tenant_id=uuid.uuid4(), actor_id=None,
            plate=PLATE, canton="ZH", valid_from=swiss_today(), move_from=(answered,),
        )

    def merge(session: Session) -> None:
        _merge(session, duplicate_id=duplicate_id, survivor_id=survivor_id)

    first = threading.Thread(target=run, args=(register,), name="register")
    second = threading.Thread(target=run, args=(merge,), name="merge")
    first.start()
    free: bool | None = None
    try:
        wait_until_paused(inside, first, errors, "the recording never reached the cars")
        second.start()
        found = _done_or_waiting(engine, second)
        if found == "waits":
            with engine.connect() as conn:
                conn.execute(
                    text("SELECT id FROM vehicle_mdm WHERE id IN (:a, :b) FOR NO KEY UPDATE NOWAIT"),
                    {"a": duplicate_id, "b": survivor_id},
                )
                free = True
                conn.rollback()
    finally:
        release.set()
        first.join(timeout=LOCK_WAIT_SECONDS)
        if second.ident is not None:
            second.join(timeout=LOCK_WAIT_SECONDS)
    assert not first.is_alive() and not second.is_alive()

    assert errors == []
    db_session.expire_all()
    # The register and each car's row of the list «Fahrzeuge» name the one car that carries the plate.
    cars = [duplicate_id, survivor_id, taker_id]
    assert current_plates(db_session, group_id=GROUP, vehicle_ids=cars) == {taker_id: PLATE}
    listed = db_session.execute(select(GroupVehicle.vehicle_id, GroupVehicle.grid_plate)).all()
    assert {row.vehicle_id: row.grid_plate for row in listed} == {survivor_id: None, taker_id: PLATE}
    ended = db_session.get(VehiclePlate, held.id)
    assert (ended.vehicle_id, ended.valid_to) == (survivor_id, swiss_today() - dt.timedelta(days=1))
    assert (found, free) == ("waits", True)


def _record_locks(monkeypatch) -> list[str]:
    locked: list[str] = []
    real = plate_service.lock_plate

    def lock(db, *, group_id, plate, canton):
        locked.append(plate)
        real(db, group_id=group_id, plate=plate, canton=canton)

    monkeypatch.setattr(plate_service, "lock_plate", lock)
    return locked


def test_every_assignment_that_moves_is_locked_in_one_order(db_session, pair, monkeypatch):
    """Ended ones and those of another group's register move too. Two merges at once take the plates
    they share in the same order."""

    duplicate_id, survivor_id, _taker = pair
    yesterday = swiss_today() - dt.timedelta(days=1)
    seed_plate(db_session, vehicle_id=duplicate_id, group_id=GROUP, plate="AG 5", valid_to=yesterday)
    seed_plate(db_session, vehicle_id=duplicate_id, group_id=uuid.UUID(int=1), plate="ZH 9")
    seed_plate(db_session, vehicle_id=survivor_id, group_id=GROUP, plate="BE 7")  # it moves nowhere
    locked = _record_locks(monkeypatch)

    _merge(db_session, duplicate_id=duplicate_id, survivor_id=survivor_id)

    assert locked == ["ZH 9", "AG 5", PLATE]  # by group, canton and plate
    db_session.expire_all()
    moved = db_session.scalars(select(VehiclePlate).where(VehiclePlate.vehicle_id == survivor_id)).all()
    assert {row.plate for row in moved} == {"ZH 9", "AG 5", PLATE, "BE 7"}


def test_a_plate_recorded_while_the_merge_takes_its_locks_is_locked_and_moved_too(
    db_session, engine, pair, monkeypatch
):
    """Read before the locks, the duplicate's plates may be one more once the cars are held. The merge
    starts its locks again, in order, and never adds one while it holds the cars."""

    duplicate_id, survivor_id, _taker = pair
    locked = _record_locks(monkeypatch)
    real = plate_service.list_values.lock_cars
    seeded: list[uuid.UUID] = []

    def racing(db, vehicle_ids):
        if not seeded and locked == [PLATE]:  # the merge has the plate it read and goes for the cars
            seeded.append(uuid.uuid4())  # not again for the other desk's own
            with Session(engine) as other:
                seeded[0] = seed_plate(other, vehicle_id=duplicate_id, group_id=GROUP, plate="AG 5").id
            assert locked == [PLATE, "AG 5"]
        real(db, vehicle_ids)

    monkeypatch.setattr(plate_service.list_values, "lock_cars", racing)

    _merge(db_session, duplicate_id=duplicate_id, survivor_id=survivor_id)

    assert locked == [PLATE, "AG 5", "AG 5", PLATE]  # the other desk's one, then the merge's two in order
    db_session.expire_all()
    assert db_session.get(VehiclePlate, seeded[0]).vehicle_id == survivor_id
