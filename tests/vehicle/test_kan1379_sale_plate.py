"""KAN-1379: the plate a contract gives its car reaches the group's register from the contract's own
statements, and a correction takes back exactly what the contract had recorded. On Postgres.
"""

from __future__ import annotations

import datetime as dt
import threading
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.audit_model import AuditEvent
from app.core.errors import ConflictError
from app.core.outbox_model import OutboxMessage
from app.vehicle.consumers import handle_contract_plate_recorded_message, handle_invoice_requested_message
from app.vehicle.models.plate import VehiclePlate
from app.vehicle.models.sale_plate import VehicleSalePlate
from app.vehicle.models.vehicle_mdm import VehicleMdm
from app.vehicle.public import check_plate_handover
from app.vehicle.services import plate as plate_service
from app.vehicle.services.merge import merge_vehicle_records
from app.vehicle.services.plate import (
    PlateVersionRef,
    current_plates,
    end_plate,
    record_plate,
    resolve_plate,
    swiss_today,
)
from app.vehicle.services.vehicle_mdm import create_vehicle_mdm
from tests.plate_support import seed_plate
from tests.postgres_only import ROW_LOCKS
from tests.race_support import LOCK_WAIT_SECONDS, hold_until_released, wait_until_paused
from tests.vin_support import unique_vin

pytestmark = ROW_LOCKS

GROUP = uuid.UUID(int=1379)
TENANT = uuid.UUID(int=13790)
A_DAY = dt.timedelta(days=1)
WRONG, RIGHT = "ZH 137901", "ZH 137910"


def _car(db: Session) -> uuid.UUID:
    record = create_vehicle_mdm(db, vin=unique_vin(), catalogue_variant_id=None)
    db.commit()
    return record.id


def _plate(plate: str, valid_from: dt.date) -> dict:
    return {"plate": plate, "canton": plate.split()[0], "validFrom": valid_from.isoformat()}


NO_PLATE = {"plate": None, "canton": None, "validFrom": None}


def _message(event_type: str, contract_id: uuid.UUID, payload: dict) -> OutboxMessage:
    return OutboxMessage(
        id=uuid.uuid4(), event_type=event_type, tenant_id=TENANT, producer="sales", aggregate_type="sales_contract",
        aggregate_id=contract_id, correlation_id=uuid.uuid4(), payload=payload, occurred_at=dt.datetime.now(dt.UTC),
    )


def _fact(
    contract_id, vehicle_id, revision, stated, *, replaces=None, move_from=(), actor=None, invoiced=None
) -> OutboxMessage:
    return _message(
        "sales.contract.plate_recorded",
        contract_id,
        {
            "contractId": str(contract_id), "contractNumber": "C-001379", "reopenCount": 0, "groupId": str(GROUP),
            "vehicleId": str(vehicle_id), "revision": revision, **stated, "replaces": replaces,
            "moveFrom": [{"plateId": str(ref.plate_id), "version": ref.version} for ref in move_from],
            "recordedBy": str(actor) if actor else None,
            "invoiceRequestedAt": invoiced.isoformat() if invoiced else None,
        },
    )


def _apply(db: Session, message: OutboxMessage) -> None:
    handler = (
        handle_contract_plate_recorded_message
        if message.event_type == "sales.contract.plate_recorded"
        else handle_invoice_requested_message
    )
    handler(db, message)
    db.commit()
    db.expire_all()


def _old_invoice_requested(contract_id, vehicle_id, plate: str, valid_from: dt.date) -> OutboxMessage:
    """As Sales published it before KAN-1379, the plate in it; its oldest rows named no contract number."""

    return _message(
        "sales.contract.invoice_requested",
        contract_id,
        {
            "groupId": str(GROUP), "vehicleId": str(vehicle_id), "vin": None, "plate": plate, "canton": "ZH",
            "moveFrom": [], "deliveryDate": valid_from.isoformat(), "requestedOn": valid_from.isoformat(),
            "requestedBy": None,
        },
    )


def _history(db: Session, vehicle_id) -> list[tuple[str, dt.date, dt.date | None]]:
    rows = db.scalars(select(VehiclePlate).where(VehiclePlate.vehicle_id == vehicle_id).order_by(VehiclePlate.id))
    return [(row.plate, row.valid_from, row.valid_to) for row in rows]


def _current(db: Session, vehicle_id) -> str | None:
    return current_plates(db, group_id=GROUP, vehicle_ids=[vehicle_id]).get(vehicle_id)


@pytest.fixture()
def today() -> dt.date:
    return swiss_today()


def test_the_plate_is_the_cars_from_the_day_it_was_registered(db_session, today):
    car, contract, seller = _car(db_session), uuid.uuid4(), uuid.uuid4()
    registered = today - 3 * A_DAY

    _apply(db_session, _fact(contract, car, 1, _plate(RIGHT, registered), actor=seller))

    row = db_session.scalars(select(VehiclePlate)).one()
    assert (row.vehicle_id, row.plate, row.canton, row.valid_from, row.valid_to) == (car, RIGHT, "ZH", registered, None)
    assert (row.group_id, row.recording_tenant_id) == (GROUP, TENANT)
    remembered = db_session.scalars(select(VehicleSalePlate)).one()
    assert (remembered.contract_id, remembered.contract_number) == (contract, "C-001379")
    assert (remembered.revision, remembered.plate_id) == (1, row.id)
    assert db_session.scalars(select(AuditEvent.actor_id).where(AuditEvent.entity_id == row.id)).all() == [seller]


def test_a_correction_of_the_same_day_leaves_one_plate_and_frees_the_wrong_one(db_session, today):
    car, other, contract = _car(db_session), _car(db_session), uuid.uuid4()
    _apply(db_session, _fact(contract, car, 1, _plate(WRONG, today)))

    _apply(db_session, _fact(contract, car, 2, _plate(RIGHT, today), replaces=_plate(WRONG, today)))

    assert _history(db_session, car) == [(WRONG, today, today - A_DAY), (RIGHT, today, None)]
    assert _current(db_session, car) == RIGHT
    assert resolve_plate(db_session, group_id=GROUP, plate=WRONG, canton="ZH", include_historical=True) == []
    voided = db_session.scalars(select(VehiclePlate).where(VehiclePlate.plate == WRONG)).one()
    last = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_id == voided.id).order_by(AuditEvent.id.desc())
    ).first()
    assert (last.action, last.reason) == ("plate_voided", "corrected on contract C-001379")
    # Nobody is asked about the car it never was on.
    record_plate(
        db_session, vehicle_id=other, group_id=GROUP, recording_tenant_id=TENANT, actor_id=None, plate=WRONG,
        canton="ZH", valid_from=today,
    )
    db_session.commit()
    assert _current(db_session, other) == WRONG


def test_two_plates_typed_the_wrong_way_round_are_swapped_the_same_day(db_session, today):
    one, two = _car(db_session), _car(db_session)
    first, second = uuid.uuid4(), uuid.uuid4()
    _apply(db_session, _fact(first, one, 1, _plate(WRONG, today)))
    _apply(db_session, _fact(second, two, 1, _plate(RIGHT, today)))

    _apply(db_session, _fact(first, one, 2, NO_PLATE, replaces=_plate(WRONG, today)))
    _apply(db_session, _fact(second, two, 2, _plate(WRONG, today), replaces=_plate(RIGHT, today)))
    _apply(db_session, _fact(first, one, 3, _plate(RIGHT, today)))

    assert (_current(db_session, one), _current(db_session, two)) == (RIGHT, WRONG)


@pytest.mark.parametrize("moved_by", [-5, 5])
def test_a_corrected_day_moves_the_whole_assignment(db_session, today, moved_by):
    car, contract = _car(db_session), uuid.uuid4()
    before, after = today - 10 * A_DAY, today + (moved_by - 10) * A_DAY
    _apply(db_session, _fact(contract, car, 1, _plate(RIGHT, before)))

    _apply(db_session, _fact(contract, car, 2, _plate(RIGHT, after), replaces=_plate(RIGHT, before)))

    assert _history(db_session, car) == [(RIGHT, before, before - A_DAY), (RIGHT, after, None)]


def test_a_withdrawn_plate_is_no_longer_the_cars(db_session, today):
    car, contract = _car(db_session), uuid.uuid4()
    _apply(db_session, _fact(contract, car, 1, _plate(RIGHT, today - A_DAY)))

    _apply(db_session, _fact(contract, car, 2, NO_PLATE, replaces=_plate(RIGHT, today - A_DAY)))

    assert _current(db_session, car) is None
    assert db_session.scalars(select(VehicleSalePlate.plate_id)).one() is None


def test_the_latest_statement_wins_in_any_order_and_any_number_of_times(db_session, today):
    car, contract = _car(db_session), uuid.uuid4()
    first = _fact(contract, car, 1, _plate(WRONG, today))
    second = _fact(contract, car, 2, _plate(RIGHT, today), replaces=_plate(WRONG, today))

    for message in (second, first, second, first):
        _apply(db_session, message)

    assert _history(db_session, car) == [(RIGHT, today, None)]


def test_an_assignment_somebody_entered_in_vehicles_is_never_taken_back(db_session, today):
    """The car carried the plate already, so the contract recorded nothing and has nothing to take back."""

    car, contract = _car(db_session), uuid.uuid4()
    seed_plate(db_session, vehicle_id=car, group_id=GROUP, plate=WRONG, valid_from=today - 30 * A_DAY)
    _apply(db_session, _fact(contract, car, 1, _plate(WRONG, today)))
    assert db_session.scalars(select(VehicleSalePlate.plate_id)).one() is None

    _apply(db_session, _fact(contract, car, 2, _plate(RIGHT, today), replaces=_plate(WRONG, today)))

    assert _history(db_session, car) == [(WRONG, today - 30 * A_DAY, None), (RIGHT, today, None)]


def test_an_assignment_ended_in_vehicles_meanwhile_stays_as_it_was_ended(db_session, today):
    car, contract = _car(db_session), uuid.uuid4()
    _apply(db_session, _fact(contract, car, 1, _plate(WRONG, today - 9 * A_DAY)))
    row = db_session.scalars(select(VehiclePlate)).one()
    end_plate(
        db_session, row=row, valid_to=today - 2 * A_DAY, expected_version=row.version, actor_id=None, tenant_id=TENANT
    )
    db_session.commit()

    _apply(db_session, _fact(contract, car, 2, _plate(RIGHT, today), replaces=_plate(WRONG, today - 9 * A_DAY)))

    assert _history(db_session, car) == [(WRONG, today - 9 * A_DAY, today - 2 * A_DAY), (RIGHT, today, None)]


def test_a_merged_car_is_its_survivor(db_session, today):
    duplicate, survivor, contract = _car(db_session), _car(db_session), uuid.uuid4()
    _apply(db_session, _fact(contract, duplicate, 1, _plate(WRONG, today)))
    _merge(db_session, duplicate_id=duplicate, survivor_id=survivor)
    db_session.commit()

    _apply(db_session, _fact(contract, duplicate, 2, _plate(RIGHT, today), replaces=_plate(WRONG, today)))

    assert (_current(db_session, survivor), _history(db_session, duplicate)) == (RIGHT, [])
    check = check_plate_handover(
        db_session, group_id=GROUP, vehicle_id=duplicate, plate=RIGHT, canton="ZH", valid_from=today
    )
    assert check.already_on_vehicle


def test_the_move_the_user_agreed_to_ends_the_other_cars_assignment(db_session, today):
    car, other, contract = _car(db_session), _car(db_session), uuid.uuid4()
    held = seed_plate(db_session, vehicle_id=other, group_id=GROUP, plate=RIGHT, valid_from=today - 90 * A_DAY)

    _apply(
        db_session, _fact(contract, car, 1, _plate(RIGHT, today), move_from=[PlateVersionRef(held.id, held.version)])
    )

    assert _history(db_session, other) == [(RIGHT, today - 90 * A_DAY, today - A_DAY)]
    assert _current(db_session, car) == RIGHT


def test_a_plate_that_went_elsewhere_meanwhile_is_refused_and_changes_nothing(db_session, today):
    car, other, contract = _car(db_session), _car(db_session), uuid.uuid4()
    _apply(db_session, _fact(contract, car, 1, _plate(WRONG, today)))
    seed_plate(db_session, vehicle_id=other, group_id=GROUP, plate=RIGHT, valid_from=today - 90 * A_DAY)

    with pytest.raises(ConflictError) as refused:
        _apply(db_session, _fact(contract, car, 2, _plate(RIGHT, today), replaces=_plate(WRONG, today)))
    db_session.rollback()

    assert refused.value.details["reason"] == "plate_current_on_other_vehicle"
    assert (_current(db_session, car), _current(db_session, other)) == (WRONG, RIGHT)
    assert db_session.scalars(select(VehicleSalePlate.revision)).one() == 1


# --- the facts published before KAN-1379 --------------------------------------------


def test_a_pending_old_invoice_request_records_its_plate_and_can_be_corrected(db_session, today):
    car, contract = _car(db_session), uuid.uuid4()
    _apply(db_session, _old_invoice_requested(contract, car, WRONG, today))
    assert _current(db_session, car) == WRONG
    remembered = db_session.scalars(select(VehicleSalePlate)).one()
    assert (remembered.revision, remembered.contract_number) == (0, None)

    _apply(db_session, _fact(contract, car, 1, _plate(RIGHT, today), replaces=_plate(WRONG, today)))

    assert _history(db_session, car) == [(WRONG, today, today - A_DAY), (RIGHT, today, None)]
    assert db_session.scalars(select(VehicleSalePlate.contract_number)).one() == "C-001379"


def test_an_old_invoice_request_that_arrives_after_the_correction_changes_nothing(db_session, today):
    car, contract = _car(db_session), uuid.uuid4()
    _apply(db_session, _fact(contract, car, 1, _plate(RIGHT, today), replaces=_plate(WRONG, today)))

    _apply(db_session, _old_invoice_requested(contract, car, WRONG, today))

    assert _history(db_session, car) == [(RIGHT, today, None)]


@pytest.mark.parametrize(("requested", "voided"), [(-A_DAY, True), (A_DAY, False)], ids=["the-sale's", "older"])
def test_a_plate_recorded_before_contracts_were_remembered(db_session, today, requested, voided):
    """The invoice request recorded it, unless it was there before: then somebody had entered it in
    Vehicles, and the request found it on the car."""

    car, contract, sold = _car(db_session), uuid.uuid4(), today - 40 * A_DAY
    row = seed_plate(db_session, vehicle_id=car, group_id=GROUP, plate=WRONG, valid_from=sold, recording_tenant_id=TENANT)
    db_session.commit()

    _apply(
        db_session,
        _fact(contract, car, 1, _plate(RIGHT, sold), replaces=_plate(WRONG, sold), invoiced=row.created_at + requested),
    )

    assert _history(db_session, car) == [(WRONG, sold, sold - A_DAY if voided else None), (RIGHT, sold, None)]


def test_an_entry_made_in_vehicles_stays_when_the_contracts_first_statement_never_arrived(db_session, today):
    car, contract = _car(db_session), uuid.uuid4()
    seed_plate(db_session, vehicle_id=car, group_id=GROUP, plate=WRONG, valid_from=today, recording_tenant_id=TENANT)
    long_ago = dt.datetime.now(dt.UTC) - A_DAY

    _apply(
        db_session,
        _fact(contract, car, 2, _plate(RIGHT, today), replaces=_plate(WRONG, today), invoiced=long_ago),
    )

    assert _history(db_session, car) == [(WRONG, today, None), (RIGHT, today, None)]


def test_the_same_statement_again_leaves_the_assignment_alone(db_session, today):
    car, contract = _car(db_session), uuid.uuid4()
    _apply(db_session, _fact(contract, car, 1, _plate(RIGHT, today)))
    _apply(db_session, _fact(contract, car, 2, _plate(RIGHT, today), replaces=_plate(RIGHT, today)))
    assert _history(db_session, car) == [(RIGHT, today, None)]

    _apply(db_session, _fact(contract, car, 3, NO_PLATE, replaces=_plate(RIGHT, today)))
    assert _history(db_session, car) == [(RIGHT, today, today - A_DAY)]


def test_the_same_plate_stated_for_another_car_moves_there(db_session, today):
    car, other, contract = _car(db_session), _car(db_session), uuid.uuid4()
    _apply(db_session, _fact(contract, car, 1, _plate(RIGHT, today)))

    _apply(db_session, _fact(contract, other, 2, _plate(RIGHT, today), replaces=_plate(RIGHT, today)))

    assert _history(db_session, car) == [(RIGHT, today, today - A_DAY)]
    assert _history(db_session, other) == [(RIGHT, today, None)]


@pytest.mark.parametrize("first_day", [-5, 0, 5])
def test_no_reader_of_the_register_finds_a_voided_assignment(db_session, today, first_day):
    """Each way the register is read, but for the car's own history, which shows it as never valid."""

    car, contract, day = _car(db_session), uuid.uuid4(), today + first_day * A_DAY
    _apply(db_session, _fact(contract, car, 1, _plate(WRONG, day)))
    _apply(db_session, _fact(contract, car, 2, NO_PLATE, replaces=_plate(WRONG, day)))
    voided = db_session.scalars(select(VehiclePlate).where(VehiclePlate.vehicle_id == car)).one()

    assert not plate_service.was_valid(voided)
    for historical in (False, True):
        found = resolve_plate(
            db_session, plate=WRONG, canton="ZH", group_id=GROUP, include_historical=historical, as_of=day
        )
        assert found == []
    assert _current(db_session, car) is None
    of_the_list = [
        of(VehicleMdm.id, group_id=GROUP, today=today)
        for of in (plate_service.current_plate_of, plate_service.next_plate_change_of)
    ]
    assert tuple(db_session.execute(select(*of_the_list).where(VehicleMdm.id == car)).one()) == (None, None)
    assert not plate_service.overlaps(voided, valid_from=day - A_DAY, valid_to=None)
    assert plate_service.list_plates_for_vehicle(db_session, vehicle_id=car, group_id=GROUP) == [voided]


# --- what Sales asks before it states a correction ----------------------------------


def test_the_check_asks_about_the_car_the_plate_was_on_in_the_days_gained(db_session, today):
    """The plate moved here from another car. Dated back, it is on both on those days: the user is asked."""

    car, other, contract = _car(db_session), _car(db_session), uuid.uuid4()
    held = seed_plate(db_session, vehicle_id=other, group_id=GROUP, plate=RIGHT, valid_from=today - 90 * A_DAY)
    _apply(
        db_session, _fact(contract, car, 1, _plate(RIGHT, today), move_from=[PlateVersionRef(held.id, held.version)])
    )

    def ask(valid_from: dt.date):
        return check_plate_handover(
            db_session, group_id=GROUP, vehicle_id=car, plate=RIGHT, canton="ZH", valid_from=valid_from,
            replaces_from=today,
        )

    assert not ask(today + A_DAY).already_on_vehicle
    with pytest.raises(ConflictError) as refused:
        ask(today - 5 * A_DAY)
    assert [holder["vehicleId"] for holder in refused.value.details["holders"]] == [str(other)]


# --- two writers at once ------------------------------------------------------------


def _merge(session: Session, *, duplicate_id: uuid.UUID, survivor_id: uuid.UUID) -> None:
    duplicate, survivor = session.get(VehicleMdm, duplicate_id), session.get(VehicleMdm, survivor_id)
    merge_vehicle_records(
        session, duplicate_id=duplicate_id, survivor_id=survivor_id, duplicate_version=duplicate.version,
        survivor_version=survivor.version, actor_id=uuid.uuid4(), tenant_id=uuid.uuid4(),
    )


def _race(engine, first, second, *, monkeypatch) -> list[Exception]:
    """`first` pauses where it takes the cars; `second` runs into its locks; then both finish."""

    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    inside, release = threading.Event(), threading.Event()
    errors: list[Exception] = []
    real_lock_cars = plate_service.list_values.lock_cars

    def pausing_lock_cars(db, vehicle_ids):
        if threading.current_thread().name == "first" and not inside.is_set():
            inside.set()
            hold_until_released(release)
        real_lock_cars(db, vehicle_ids)

    monkeypatch.setattr(plate_service.list_values, "lock_cars", pausing_lock_cars)

    def run(work) -> None:
        with factory() as session:
            try:
                work(session)
                session.commit()
            except Exception as exc:  # noqa: BLE001 - told by the caller's assertion
                session.rollback()
                errors.append(exc)

    one = threading.Thread(target=run, args=(first,), name="first")
    two = threading.Thread(target=run, args=(second,), name="second")
    one.start()
    try:
        wait_until_paused(inside, one, errors, "the first writer never reached the cars")
        two.start()
        two.join(timeout=1)
        assert two.is_alive(), "the second writer did not wait for the first"
    finally:
        release.set()
        one.join(timeout=LOCK_WAIT_SECONDS)
        if two.ident is not None:
            two.join(timeout=LOCK_WAIT_SECONDS)
    assert not one.is_alive() and not two.is_alive()
    return errors


def test_two_workers_with_two_statements_of_one_contract_end_on_the_latest(db_session, engine, today, monkeypatch):
    car, contract = _car(db_session), uuid.uuid4()
    first = _fact(contract, car, 1, _plate(WRONG, today))
    second = _fact(contract, car, 2, _plate(RIGHT, today), replaces=_plate(WRONG, today))

    errors = _race(
        engine,
        lambda session: handle_contract_plate_recorded_message(session, first),
        lambda session: handle_contract_plate_recorded_message(session, second),
        monkeypatch=monkeypatch,
    )

    assert errors == []
    db_session.expire_all()
    assert _current(db_session, car) == RIGHT
    assert _history(db_session, car) == [(WRONG, today, today - A_DAY), (RIGHT, today, None)]


def test_a_correction_and_a_merge_of_the_same_car_do_not_wait_for_each_other(db_session, engine, today, monkeypatch):
    """The correction holds both plates and wants the car; the merge wants the car's plate first. It
    waits there, and moves what the correction recorded."""

    car, survivor, contract = _car(db_session), _car(db_session), uuid.uuid4()
    _apply(db_session, _fact(contract, car, 1, _plate(WRONG, today)))
    second = _fact(contract, car, 2, _plate(RIGHT, today), replaces=_plate(WRONG, today))

    errors = _race(
        engine,
        lambda session: handle_contract_plate_recorded_message(session, second),
        lambda session: _merge(session, duplicate_id=car, survivor_id=survivor),
        monkeypatch=monkeypatch,
    )

    assert errors == []
    db_session.expire_all()
    assert _current(db_session, survivor) == RIGHT
    assert _history(db_session, car) == []


def test_a_correction_that_waited_for_the_merge_is_tried_again_on_the_survivor(db_session, engine, today, monkeypatch):
    car, survivor, contract = _car(db_session), _car(db_session), uuid.uuid4()
    _apply(db_session, _fact(contract, car, 1, _plate(WRONG, today)))
    second = _fact(contract, car, 2, _plate(RIGHT, today), replaces=_plate(WRONG, today))

    errors = _race(
        engine,
        lambda session: _merge(session, duplicate_id=car, survivor_id=survivor),
        lambda session: handle_contract_plate_recorded_message(session, second),
        monkeypatch=monkeypatch,
    )

    assert [error.details["reason"] for error in errors] == ["vehicle_merged"]
    db_session.expire_all()
    _apply(db_session, second)
    assert _current(db_session, survivor) == RIGHT
    assert _history(db_session, survivor) == [(WRONG, today, today - A_DAY), (RIGHT, today, None)]
