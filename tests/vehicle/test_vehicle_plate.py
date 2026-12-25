"""The Kontrollschild register (ADR-039; KAN-467 — Anto, 2026-10-31: one
register per dealer group, and a plate current on another car of the group
moves once the user confirms). The rules that need their own tests, not a
code review: one spelling, the group's register only, the move, the
Wechselschild of at most two, ending without deleting, the plate with its
canton in the audit row of every write (KAN-1169), and two concurrent
recordings never both winning.
"""

import datetime as dt
import os
import threading
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.audit_model import AuditEvent
from app.core.errors import ConflictError, UnprocessableEntityError
from app.vehicle.models.plate import VehiclePlate
from app.vehicle.services.plate import (
    PLATE_ENTITY_TYPE,
    PlateVersionRef,
    end_plate,
    normalise_kontrollschild,
    record_plate,
    resolve_plate,
)
from app.vehicle.services.vehicle_mdm import create_vehicle_mdm
from tests.race_support import LOCK_WAIT_SECONDS, hold_until_released, wait_until_a_backend_waits_on_a_lock

TODAY = dt.date(2026, 8, 28)
GROUP = uuid.uuid4()
OTHER_GROUP = uuid.uuid4()
TENANT_ID = uuid.uuid4()


def _vehicle(db_session, vin: str):
    return create_vehicle_mdm(db_session, vin=vin, catalogue_variant_id=None)


def _record(db_session, vehicle, plate="ZH 123456", *, group=GROUP, valid_from=TODAY, **kwargs) -> VehiclePlate:
    row = record_plate(
        db_session, vehicle_id=vehicle.id, group_id=group, recording_tenant_id=TENANT_ID, actor_id=None,
        plate=plate, canton=plate.split()[0], valid_from=valid_from, **kwargs,
    )
    db_session.commit()
    return row


def _reason(excinfo) -> str:
    return excinfo.value.details["reason"]


@pytest.mark.parametrize("typed", ["ZH 123456", "zh123456", "123456", "ZH 123 456", "ZH-123.456"])
def test_a_plate_is_stored_in_one_spelling(typed):
    assert normalise_kontrollschild(canton="zh", plate=typed) == ("ZH", "ZH 123456")


@pytest.mark.parametrize(
    ("canton", "plate", "reason"),
    [("XX", "123456", "plate_canton_invalid"), ("ZH", "0123", "plate_invalid"), ("ZH", "1234567", "plate_invalid"),
     ("ZH", "BE 1234", "plate_invalid"), ("ZH", "", "plate_invalid")],
)
def test_what_is_no_kontrollschild_is_refused(canton, plate, reason):
    with pytest.raises(UnprocessableEntityError) as excinfo:
        normalise_kontrollschild(canton=canton, plate=plate)
    assert _reason(excinfo) == reason


def test_a_plate_current_on_another_car_of_the_group_is_refused_naming_that_car(db_session):
    old_car = _vehicle(db_session, "ZAR94000007123456")
    new_car = _vehicle(db_session, "WVWZZZ1JZXW000001")
    held = _record(db_session, old_car, valid_from=dt.date(2024, 3, 1))

    with pytest.raises(ConflictError) as excinfo:
        _record(db_session, new_car)
    db_session.rollback()

    assert _reason(excinfo) == "plate_current_on_other_vehicle"
    [holder] = excinfo.value.details["holders"]
    assert holder["plateId"] == str(held.id)
    assert (holder["vehicleNumber"], holder["vin"]) == (old_car.vehicle_number, old_car.vin)
    assert holder["validFrom"] == "2024-03-01"
    assert db_session.scalars(select(VehiclePlate).where(VehiclePlate.vehicle_id == new_car.id)).all() == []


def test_confirming_the_move_ends_the_other_assignment_the_day_before(db_session):
    old_car = _vehicle(db_session, "ZAR94000007123456")
    new_car = _vehicle(db_session, "WVWZZZ1JZXW000001")
    held = _record(db_session, old_car, valid_from=dt.date(2024, 3, 1))

    moved = _record(db_session, new_car, move_from=[PlateVersionRef(held.id, held.version)])

    db_session.refresh(held)
    assert held.valid_to == TODAY - dt.timedelta(days=1)
    assert held.version == 2
    assert (moved.vehicle_id, moved.valid_from, moved.valid_to) == (new_car.id, TODAY, None)
    [current] = resolve_plate(db_session, group_id=GROUP, plate="ZH 123456", canton="ZH", as_of=TODAY)
    assert current.vehicle_id == new_car.id


def test_a_move_names_exactly_the_assignments_the_refusal_listed(db_session):
    old_car = _vehicle(db_session, "ZAR94000007123456")
    new_car = _vehicle(db_session, "WVWZZZ1JZXW000001")
    _record(db_session, old_car, valid_from=dt.date(2024, 3, 1))

    with pytest.raises(ConflictError) as excinfo:
        _record(db_session, new_car, move_from=[PlateVersionRef(uuid.uuid4(), 1)])
    db_session.rollback()

    assert _reason(excinfo) == "plate_current_on_other_vehicle"


def test_a_move_answered_at_a_stale_version_is_refused(db_session):
    """The other car's assignment changed since the refusal showed it (ended,
    grouped): the move is that row's If-Match, and a stale one is a 409."""

    old_car = _vehicle(db_session, "ZAR94000007123456")
    new_car = _vehicle(db_session, "WVWZZZ1JZXW000001")
    held = _record(db_session, old_car, valid_from=dt.date(2024, 3, 1))

    with pytest.raises(ConflictError) as excinfo:
        _record(db_session, new_car, move_from=[PlateVersionRef(held.id, held.version + 1)])
    db_session.rollback()

    assert excinfo.value.details["currentVersion"] == held.version
    db_session.refresh(held)
    assert held.valid_to is None


def test_a_wechselschild_with_a_car_the_refusal_did_not_name_names_nobody(db_session):
    """A guessed partner id must never become a plate lookup (KAN-467 review)."""

    car_a = _vehicle(db_session, "ZAR94000007123456")
    car_b = _vehicle(db_session, "WVWZZZ1JZXW000001")
    _record(db_session, car_a, "TG 41277", valid_from=dt.date(2024, 1, 1))

    with pytest.raises(ConflictError) as excinfo:
        _record(db_session, car_b, "TG 41277", wechselschild_with=PlateVersionRef(uuid.uuid4(), 1))
    db_session.rollback()

    assert excinfo.value.details == {"reason": "plate_wechselschild_not_possible"}


def test_a_plate_cannot_move_from_an_assignment_that_starts_later(db_session):
    old_car = _vehicle(db_session, "ZAR94000007123456")
    new_car = _vehicle(db_session, "WVWZZZ1JZXW000001")
    held = _record(db_session, old_car, valid_from=TODAY)

    with pytest.raises(ConflictError) as excinfo:
        _record(db_session, new_car, valid_from=TODAY, move_from=[PlateVersionRef(held.id, held.version)])
    db_session.rollback()

    assert _reason(excinfo) == "plate_move_before_start"


def test_a_wechselschild_joins_two_cars_and_never_a_third(db_session):
    car_a = _vehicle(db_session, "ZAR94000007123456")
    car_b = _vehicle(db_session, "WVWZZZ1JZXW000001")
    car_c = _vehicle(db_session, "1HGCM82633A004352")
    first = _record(db_session, car_a, "TG 41277", valid_from=dt.date(2024, 1, 1))

    second = _record(db_session, car_b, "TG 41277", wechselschild_with=PlateVersionRef(first.id, first.version))

    db_session.refresh(first)
    assert first.plate_group_id is not None and first.plate_group_id == second.plate_group_id
    assert first.is_interchangeable and second.is_interchangeable
    pair = resolve_plate(db_session, group_id=GROUP, plate="TG 41277", canton="TG", as_of=TODAY)
    assert {r.vehicle_id for r in pair} == {car_a.id, car_b.id}

    with pytest.raises(ConflictError) as excinfo:
        _record(db_session, car_c, "TG 41277", wechselschild_with=PlateVersionRef(first.id, first.version))
    db_session.rollback()
    assert _reason(excinfo) == "plate_wechselschild_not_possible"
    assert len(excinfo.value.details["holders"]) == 2


def test_the_same_plate_twice_on_one_car_is_refused(db_session):
    car = _vehicle(db_session, "ZAR94000007123456")
    _record(db_session, car)

    with pytest.raises(ConflictError) as excinfo:
        _record(db_session, car, valid_from=TODAY + dt.timedelta(days=3))
    db_session.rollback()

    assert _reason(excinfo) == "plate_already_on_vehicle"


def test_another_groups_register_is_never_read_or_moved(db_session):
    """Anto, 2026-10-31: two groups may each hold ZH 123456 on different cars;
    neither sees, matches or moves the other's."""

    ours = _vehicle(db_session, "ZAR94000007123456")
    theirs = _vehicle(db_session, "WVWZZZ1JZXW000001")
    our_row = _record(db_session, ours, valid_from=dt.date(2024, 3, 1))

    their_row = _record(db_session, theirs, group=OTHER_GROUP)

    db_session.refresh(our_row)
    assert our_row.valid_to is None  # not moved
    assert [r.id for r in resolve_plate(db_session, group_id=GROUP, plate="ZH 123456", canton="ZH", as_of=TODAY)] == [
        our_row.id
    ]
    assert [
        r.id for r in resolve_plate(db_session, group_id=OTHER_GROUP, plate="ZH 123456", canton="ZH", as_of=TODAY)
    ] == [their_row.id]


def test_ending_an_assignment_takes_its_version_and_keeps_the_row(db_session):
    car = _vehicle(db_session, "ZAR94000007123456")
    row = _record(db_session, car, valid_from=dt.date(2024, 3, 1))

    with pytest.raises(ConflictError):
        end_plate(db_session, row=row, valid_to=TODAY, expected_version=7, actor_id=None, tenant_id=TENANT_ID)
    db_session.rollback()
    with pytest.raises(UnprocessableEntityError) as before_start:
        end_plate(
            db_session, row=row, valid_to=dt.date(2024, 2, 1), expected_version=1, actor_id=None, tenant_id=TENANT_ID
        )
    db_session.rollback()
    assert _reason(before_start) == "plate_validity_invalid"

    end_plate(db_session, row=row, valid_to=TODAY, expected_version=1, actor_id=None, tenant_id=TENANT_ID)
    db_session.commit()

    db_session.refresh(row)
    assert (row.valid_to, row.version) == (TODAY, 2)
    with pytest.raises(ConflictError) as again:
        end_plate(db_session, row=row, valid_to=TODAY, expected_version=2, actor_id=None, tenant_id=TENANT_ID)
    db_session.rollback()
    assert _reason(again) == "plate_already_ended"
    assert db_session.get(VehiclePlate, row.id) is not None


def test_resolve_plate_defaults_to_valid_today_and_historical_is_explicit(db_session):
    car = _vehicle(db_session, "ZAR94000007123456")
    _record(
        db_session, car, "AG 500000",
        valid_from=TODAY - dt.timedelta(days=365), valid_to=TODAY - dt.timedelta(days=30),
    )

    assert resolve_plate(db_session, group_id=GROUP, plate="AG 500000", canton="AG", as_of=TODAY) == []
    historical = resolve_plate(
        db_session, group_id=GROUP, plate="AG 500000", canton="AG", as_of=TODAY, include_historical=True
    )
    assert len(historical) == 1
    # A value that is no Kontrollschild finds nothing rather than raising.
    assert resolve_plate(db_session, group_id=GROUP, plate="nonsense", canton="AG", include_historical=True) == []


# --- the write audit carries the plate (Anto, 2026-12-24, KAN-1169) ---------------------------


def _audit_rows(db_session, row: VehiclePlate, action: str) -> list[AuditEvent]:
    return list(
        db_session.scalars(
            select(AuditEvent).where(
                AuditEvent.entity_type == PLATE_ENTITY_TYPE, AuditEvent.entity_id == row.id, AuditEvent.action == action
            )
        )
    )


def test_a_recorded_plate_is_audited_with_the_plate_and_its_canton(db_session):
    car = _vehicle(db_session, "ZAR94000007123456")
    row = _record(db_session, car, "ZH 284611", valid_from=dt.date(2024, 3, 1))

    [event] = _audit_rows(db_session, row, "plate_recorded")

    assert event.before is None
    assert event.after == {
        "plate": "ZH 284611", "canton": "ZH", "vehicleId": str(car.id), "validFrom": "2024-03-01", "validTo": None,
        "isInterchangeable": False, "plateGroupId": None,
    }


def test_a_moved_plate_is_audited_with_the_plate_on_both_cars(db_session):
    old_car = _vehicle(db_session, "ZAR94000007123456")
    new_car = _vehicle(db_session, "WVWZZZ1JZXW000001")
    held = _record(db_session, old_car, "ZH 284611", valid_from=dt.date(2024, 3, 1))
    moved = _record(db_session, new_car, "ZH 284611", move_from=[PlateVersionRef(held.id, held.version)])

    [ended] = _audit_rows(db_session, held, "plate_ended")
    [recorded] = _audit_rows(db_session, moved, "plate_recorded")

    for side in (ended.before, ended.after, recorded.after):
        assert (side["plate"], side["canton"]) == ("ZH 284611", "ZH")
    # Beside the validity, as before: the old car's assignment ends the day before the new one starts.
    assert (ended.before["validTo"], ended.after["validTo"]) == (None, (TODAY - dt.timedelta(days=1)).isoformat())
    assert (ended.after["vehicleId"], recorded.after["vehicleId"]) == (str(old_car.id), str(new_car.id))


def test_an_ended_plate_is_audited_with_the_plate_and_its_canton(db_session):
    car = _vehicle(db_session, "ZAR94000007123456")
    row = _record(db_session, car, "GE 41277", valid_from=dt.date(2024, 3, 1))
    end_plate(db_session, row=row, valid_to=TODAY, expected_version=1, actor_id=None, tenant_id=TENANT_ID)
    db_session.commit()

    [event] = _audit_rows(db_session, row, "plate_ended")

    for side in (event.before, event.after):
        assert (side["plate"], side["canton"]) == ("GE 41277", "GE")
    assert (event.before["validTo"], event.after["validTo"]) == (None, TODAY.isoformat())


def test_a_wechselschild_is_audited_with_the_plate_on_both_cars(db_session):
    car_a = _vehicle(db_session, "ZAR94000007123456")
    car_b = _vehicle(db_session, "WVWZZZ1JZXW000001")
    first = _record(db_session, car_a, "TG 41277", valid_from=dt.date(2024, 1, 1))
    second = _record(db_session, car_b, "TG 41277", wechselschild_with=PlateVersionRef(first.id, first.version))
    db_session.refresh(first)

    [grouped] = _audit_rows(db_session, first, "plate_wechselschild_formed")
    [recorded] = _audit_rows(db_session, second, "plate_recorded")

    for side in (grouped.before, grouped.after, recorded.after):
        assert (side["plate"], side["canton"]) == ("TG 41277", "TG")
    # Beside the plate group, as before: both cars' rows name the one Wechselschild.
    assert grouped.before["plateGroupId"] is None
    assert grouped.after["plateGroupId"] == recorded.after["plateGroupId"] == str(first.plate_group_id)


@pytest.mark.skipif(not os.environ.get("DMS_TEST_DATABASE_URL"), reason="advisory locks are Postgres-only")
def test_two_concurrent_recordings_of_one_plate_never_both_land(db_session, engine, monkeypatch):
    """The first recording pauses after its insert, before its commit; the
    second starts meanwhile. Without the per-plate lock the second sees the
    plate free and inserts too: two current rows of one plate on two cars of
    one group."""

    from app.vehicle.services import plate as plate_service

    car_a = _vehicle(db_session, "ZAR94000007123456")
    car_b = _vehicle(db_session, "WVWZZZ1JZXW000001")
    db_session.commit()
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    first_inside, release_first = threading.Event(), threading.Event()
    real_audit = plate_service.record_audit_event

    def _pausing_audit(db, **kwargs):
        if threading.current_thread().name == "first" and not first_inside.is_set():
            first_inside.set()
            hold_until_released(release_first)
        return real_audit(db, **kwargs)

    monkeypatch.setattr(plate_service, "record_audit_event", _pausing_audit)
    outcomes: list[str] = []

    def _attempt(vehicle_id):
        with factory() as session:
            try:
                record_plate(
                    session, vehicle_id=vehicle_id, group_id=GROUP, recording_tenant_id=TENANT_ID, actor_id=None,
                    plate="ZH 777", canton="ZH", valid_from=TODAY,
                )
                session.commit()
                outcomes.append("recorded")
            except ConflictError as exc:
                session.rollback()
                outcomes.append(exc.details["reason"])

    first = threading.Thread(target=_attempt, args=(car_a.id,), name="first")
    second = threading.Thread(target=_attempt, args=(car_b.id,), name="second")
    first.start()
    try:
        assert first_inside.wait(timeout=LOCK_WAIT_SECONDS), "the first recording never reached its audit write"
        second.start()
        # The second is held by the first one's per-plate lock — observed, not slept for (KAN-1003).
        wait_until_a_backend_waits_on_a_lock(engine, "the second recording never waited for the plate's lock")
    finally:
        release_first.set()
        first.join(timeout=LOCK_WAIT_SECONDS)
        if second.ident is not None:
            second.join(timeout=LOCK_WAIT_SECONDS)
    assert not first.is_alive() and not second.is_alive()

    assert sorted(outcomes) == ["plate_current_on_other_vehicle", "recorded"]
    current = resolve_plate(db_session, group_id=GROUP, plate="ZH 777", canton="ZH", as_of=TODAY)
    assert len(current) == 1


def test_a_wechselschild_answered_at_a_stale_version_is_refused(db_session):
    car_a = _vehicle(db_session, "ZAR94000007123456")
    car_b = _vehicle(db_session, "WVWZZZ1JZXW000001")
    first = _record(db_session, car_a, "TG 41277", valid_from=dt.date(2024, 1, 1))

    with pytest.raises(ConflictError) as excinfo:
        _record(db_session, car_b, "TG 41277", wechselschild_with=PlateVersionRef(first.id, first.version + 1))
    db_session.rollback()

    assert excinfo.value.details["currentVersion"] == first.version
    db_session.refresh(first)
    assert (first.plate_group_id, first.is_interchangeable) == (None, False)


@pytest.mark.skipif(not os.environ.get("DMS_TEST_DATABASE_URL"), reason="advisory locks are Postgres-only")
def test_ending_an_assignment_a_concurrent_move_already_ended_is_refused_not_lost(db_session, engine):
    """«beenden» read the row at version 1; a move of the same plate commits
    before the end is written (version 2). Without the plate lock and the
    re-read under it, the end's version check passes on its stale read and
    overwrites the move's valid_to — the move's end is silently lost."""

    old_car = _vehicle(db_session, "ZAR94000007123456")
    new_car = _vehicle(db_session, "WVWZZZ1JZXW000001")
    held = _record(db_session, old_car, valid_from=dt.date(2024, 3, 1))
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    with factory() as ender:
        row = ender.get(VehiclePlate, held.id)  # «beenden» reads at version 1
        assert row.version == 1
        with factory() as mover:  # the move commits in between
            record_plate(
                mover, vehicle_id=new_car.id, group_id=GROUP, recording_tenant_id=TENANT_ID, actor_id=None,
                plate="ZH 123456", canton="ZH", valid_from=TODAY + dt.timedelta(days=10),
                move_from=[PlateVersionRef(held.id, 1)],
            )
            mover.commit()
        with pytest.raises(ConflictError):
            end_plate(ender, row=row, valid_to=TODAY, expected_version=1, actor_id=None, tenant_id=TENANT_ID)
        ender.rollback()

    db_session.refresh(held)
    assert held.valid_to == TODAY + dt.timedelta(days=9)  # the move's end stands
