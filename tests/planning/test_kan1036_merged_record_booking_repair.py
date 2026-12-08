"""KAN-1036 — a booking written after `planning.bookings_on_vehicle_merged` ran can still name the
merged record (Aftersales resolved the car just before the merge committed). Nothing delivers the
merge again, so the nightly `planning.merged_record_bookings.repair` (composed in
`app/planning_vehicle_merge.py`, ADR-047 addendum) moves it onto the record the car lives on now.
On Postgres.
"""

import uuid

from app import planning_vehicle_merge
from app.core import daily_scheduler
from app.daily_job_registry import register_daily_jobs
from app.planning_vehicle_merge import (
    repair_bookings_left_on_merged_records,
    run_daily_merged_record_booking_repair,
)
from app.vehicle.services.vehicle_mdm import create_vehicle_mdm
from tests.planning.test_kan939_bookings_follow_the_car import _booking, _car_of, _deliver, _merge
from tests.vin_support import unique_vin


def _car(db):
    return create_vehicle_mdm(db, vin=unique_vin(), catalogue_variant_id=None)


def test_a_booking_written_after_the_merge_was_delivered_is_moved_by_the_nightly_repair(db_session):
    survivor, duplicate, untouched = _car(db_session), _car(db_session), _car(db_session)
    message = _merge(db_session, duplicate_id=duplicate.id, survivor_id=survivor.id)
    assert _deliver(db_session, message) is True  # the consumer ran: nothing on the duplicate yet

    # Resolved before the merge committed, written after the consumer: it names the merged record.
    late = _booking(db_session, tenant_id=uuid.uuid4(), reference_id=uuid.uuid4(), car_id=duplicate.id)
    other = _booking(db_session, tenant_id=uuid.uuid4(), reference_id=uuid.uuid4(), car_id=untouched.id)
    assert _deliver(db_session, message) is False  # redelivery is skipped: the merge never comes again
    assert _car_of(db_session, late.id) == duplicate.id

    result = repair_bookings_left_on_merged_records(db_session)

    assert (result.records, result.moved, result.failed) == (1, 1, ())
    assert _car_of(db_session, late.id) == survivor.id
    assert _car_of(db_session, other.id) == untouched.id

    again = repair_bookings_left_on_merged_records(db_session)  # nothing left on a merged record
    assert (again.records, again.moved) == (0, 0)


def test_the_repair_follows_the_merge_chain_to_the_live_record(db_session):
    first, middle, end = _car(db_session), _car(db_session), _car(db_session)
    _merge(db_session, duplicate_id=first.id, survivor_id=middle.id)
    _merge(db_session, duplicate_id=middle.id, survivor_id=end.id)
    on_first = _booking(db_session, tenant_id=uuid.uuid4(), reference_id=uuid.uuid4(), car_id=first.id)
    on_middle = _booking(db_session, tenant_id=uuid.uuid4(), reference_id=uuid.uuid4(), car_id=middle.id)

    run_daily_merged_record_booking_repair(db_session)

    assert _car_of(db_session, on_first.id) == end.id
    assert _car_of(db_session, on_middle.id) == end.id


def test_the_repair_is_a_daily_job_after_reconciliation(monkeypatch):
    monkeypatch.setattr(daily_scheduler, "_REGISTRY", {})
    register_daily_jobs()
    jobs = list(daily_scheduler._REGISTRY)
    assert jobs.index("planning.merged_record_bookings.repair") > jobs.index("reconciliation.run_all")


def test_one_record_whose_move_fails_is_rolled_back_and_the_others_are_moved(db_session, monkeypatch):
    survivor_a, duplicate_a = _car(db_session), _car(db_session)
    survivor_b, duplicate_b = _car(db_session), _car(db_session)
    _merge(db_session, duplicate_id=duplicate_a.id, survivor_id=survivor_a.id)
    _merge(db_session, duplicate_id=duplicate_b.id, survivor_id=survivor_b.id)
    on_a = _booking(db_session, tenant_id=uuid.uuid4(), reference_id=uuid.uuid4(), car_id=duplicate_a.id)
    on_b = _booking(db_session, tenant_id=uuid.uuid4(), reference_id=uuid.uuid4(), car_id=duplicate_b.id)
    real_move = planning_vehicle_merge.move_bookings_of_merged_vehicle

    def failing_for_a(db, *, from_vehicle_id, to_vehicle_id):
        if from_vehicle_id == duplicate_a.id:
            real_move(db, from_vehicle_id=from_vehicle_id, to_vehicle_id=to_vehicle_id)  # flushed, then fails
            raise RuntimeError("lock timeout")
        return real_move(db, from_vehicle_id=from_vehicle_id, to_vehicle_id=to_vehicle_id)

    monkeypatch.setattr(planning_vehicle_merge, "move_bookings_of_merged_vehicle", failing_for_a)

    result = repair_bookings_left_on_merged_records(db_session)

    assert result.failed == (duplicate_a.id,)
    assert (result.records, result.moved) == (2, 1)
    assert _car_of(db_session, on_a.id) == duplicate_a.id  # rolled back, tried again the next night
    assert _car_of(db_session, on_b.id) == survivor_b.id


def test_the_merged_records_are_asked_in_batches(db_session, monkeypatch):
    survivor, duplicate = _car(db_session), _car(db_session)
    _merge(db_session, duplicate_id=duplicate.id, survivor_id=survivor.id)
    late = _booking(db_session, tenant_id=uuid.uuid4(), reference_id=uuid.uuid4(), car_id=duplicate.id)
    for _ in range(4):
        _booking(db_session, tenant_id=uuid.uuid4(), reference_id=uuid.uuid4(), car_id=uuid.uuid4())
    asked: list[int] = []
    real_find = planning_vehicle_merge.find_merged_vehicle_ids

    def counting(db, ids):
        asked.append(len(ids))
        return real_find(db, ids)

    monkeypatch.setattr(planning_vehicle_merge, "_MERGED_LOOKUP_BATCH", 2)
    monkeypatch.setattr(planning_vehicle_merge, "find_merged_vehicle_ids", counting)

    assert repair_bookings_left_on_merged_records(db_session).moved == 1
    assert asked == [2, 2, 1]
    assert _car_of(db_session, late.id) == survivor.id
