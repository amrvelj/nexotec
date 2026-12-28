"""KAN-942 (ADR-441, amending ADR-242): the plate typed for a car before its VIN enters the group's
register when the VIN gives the car its record — source «Werkstatt, vor der VIN», audited, one car of
the group at a time — and a plate on another car is a question asked before anything is written.
"""

from __future__ import annotations

import datetime as dt
import os
import threading
import uuid

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.core.audit_model import AuditEvent
from app.core.errors import ConflictError, UnprocessableEntityError
from app.core.outbox_model import OutboxMessage
from app.vehicle import public
from app.vehicle.models.configuration import VehicleConfiguration
from app.vehicle.models.plate import PlateSource, VehiclePlate
from app.vehicle.models.vehicle_mdm import VehicleMdm
from app.vehicle.public import PlateAnswer, PlateVersionRef
from app.vehicle.services import plate as plate_service
from app.vehicle.services import vehicle_mdm as vehicle_mdm_service
from app.vehicle.services.plate import swiss_today
from app.vehicle.services.workshop_plate import typed_kontrollschild
from tests.cross_context.test_configurator_hosts import _dealership, _record_configuration
from tests.plate_support import seed_plate
from tests.postgres_only import NEEDS_ITS_OWN_CONNECTION
from tests.race_support import (
    LOCK_WAIT_SECONDS,
    hold_until_released,
    wait_until_a_backend_waits_on_a_lock,
    wait_until_paused,
)
from tests.vin_support import unique_vin

pytestmark = NEEDS_ITS_OWN_CONNECTION

PLATE = "ZH 942001"
A_DAY = dt.timedelta(days=1)


@pytest.fixture()
def dealership(db_session):
    return _dealership(db_session)


def _assign(db_session, dealership, *, typed: str | None = "zh 942.001", vin: str | None = None, answer=None, config=None):
    config = config or _record_configuration(db_session, dealership.id, plate=typed)
    assigned = public.assign_vin_to_record_configuration(
        db_session, tenant_id=dealership.id, group_id=dealership.dealer_group_id, configuration_id=config.id,
        vin=vin or unique_vin(), actor_id=uuid.uuid4(), plate_answer=answer,
    )
    db_session.expire_all()
    return assigned


def _car(db_session) -> uuid.UUID:
    record = vehicle_mdm_service.create_vehicle_mdm(db_session, vin=unique_vin(), catalogue_variant_id=None)
    db_session.commit()
    return record.id


def _held(db_session, dealership, **validity) -> VehiclePlate:
    return seed_plate(
        db_session, vehicle_id=_car(db_session), group_id=dealership.dealer_group_id, plate=PLATE, **validity
    )


def _plates(db_session, vehicle_id: uuid.UUID) -> list[VehiclePlate]:
    return list(db_session.scalars(select(VehiclePlate).where(VehiclePlate.vehicle_id == vehicle_id)))


def _ref(row: VehiclePlate) -> PlateVersionRef:
    return PlateVersionRef(row.id, row.version)


@pytest.mark.parametrize(
    ("typed", "spelled"),
    [
        ("ZH 942001", ("ZH", "ZH 942001")),
        (" zh942.001 ", ("ZH", "ZH 942001")),
        ("ZH-942 001", ("ZH", "ZH 942001")),
        ("942001", None),
        ("M-AB 1234", None),
        ("ZH", None),
        ("ZH 942001 U", None),
        ("", None),
        (None, None),
    ],
)
def test_only_a_swiss_plate_with_its_canton_is_read_out_of_the_typed_text(typed, spelled):
    assert typed_kontrollschild(typed) == spelled


def test_the_vin_records_the_typed_plate_with_its_source_audited_and_stated(db_session, dealership):
    assigned = _assign(db_session, dealership)

    [row] = _plates(db_session, assigned.vehicle_id)
    assert (row.plate, row.canton, row.group_id) == (PLATE, "ZH", dealership.dealer_group_id)
    assert (row.valid_from, row.valid_to, row.source) == (swiss_today(), None, PlateSource.WORKSHOP_BEFORE_VIN)
    assert row.recording_tenant_id == dealership.id
    [audit] = db_session.scalars(select(AuditEvent).where(AuditEvent.entity_id == row.id)).all()
    assert (audit.action, audit.tenant_id) == ("plate_recorded", dealership.id)
    [fact] = db_session.scalars(select(OutboxMessage).where(OutboxMessage.aggregate_id == row.id)).all()
    assert (fact.event_type, fact.payload["vehicleId"]) == (public.PLATE_RECORDED_EVENT, str(assigned.vehicle_id))
    assert "942001" not in str(fact.payload)  # the fact never carries the plate (ADR-039)
    assert (audit.after["plate"], audit.after["canton"]) == (PLATE, "ZH")  # KAN-1169: the audit row does


@pytest.mark.parametrize("typed", ["M-AB 1234", "942001"])
def test_a_plate_the_register_does_not_take_never_holds_the_vin_back(db_session, dealership, typed):
    assigned = _assign(db_session, dealership, typed=typed)

    assert assigned.written is True
    assert _plates(db_session, assigned.vehicle_id) == []


def test_a_car_that_carries_the_plate_already_keeps_its_one_assignment(db_session, dealership):
    held = _held(db_session, dealership)
    vin = db_session.get(VehicleMdm, held.vehicle_id).vin

    assigned = _assign(db_session, dealership, vin=vin)

    assert assigned.vehicle_id == held.vehicle_id
    [row] = _plates(db_session, held.vehicle_id)
    assert (row.id, row.source, row.version) == (held.id, PlateSource.REGISTER, held.version)


def test_a_retry_does_not_record_the_plate_again(db_session, dealership):
    config = _record_configuration(db_session, dealership.id, plate=PLATE)
    vin = unique_vin()
    first = _assign(db_session, dealership, config=config, vin=vin)
    again = _assign(db_session, dealership, config=config, vin=vin)

    assert again.written is False
    assert len(_plates(db_session, first.vehicle_id)) == 1


def test_a_plate_on_another_car_is_asked_about_before_anything_is_written(db_session, dealership):
    held = _held(db_session, dealership)
    config = _record_configuration(db_session, dealership.id, plate=PLATE)
    vin = unique_vin()

    with pytest.raises(ConflictError) as asked:
        _assign(db_session, dealership, config=config, vin=vin)

    assert asked.value.details["reason"] == "plate_current_on_other_vehicle"
    [holder] = asked.value.details["holders"]
    assert (holder["plateId"], holder["vehicleId"], holder["version"]) == (
        str(held.id), str(held.vehicle_id), held.version,
    )
    db_session.expire_all()
    assert db_session.scalar(select(func.count()).select_from(VehicleMdm).where(VehicleMdm.vin == vin)) == 0
    assert db_session.get(VehicleConfiguration, config.id).vin is None


def test_another_groups_car_with_the_plate_is_never_asked_about(db_session, dealership):
    seed_plate(db_session, vehicle_id=_car(db_session), group_id=uuid.uuid4(), plate=PLATE)

    assigned = _assign(db_session, dealership)

    assert len(_plates(db_session, assigned.vehicle_id)) == 1


def test_a_new_car_takes_the_plate_and_the_other_car_loses_it(db_session, dealership):
    held = _held(db_session, dealership)

    assigned = _assign(db_session, dealership, answer=PlateAnswer(move_from=[_ref(held)]))

    db_session.refresh(held)
    [row] = _plates(db_session, assigned.vehicle_id)
    assert (held.valid_to, row.valid_from) == (swiss_today() - A_DAY, swiss_today())
    assert row.source is PlateSource.WORKSHOP_BEFORE_VIN
    ended = db_session.scalars(select(OutboxMessage).where(OutboxMessage.event_type == public.PLATE_ENDED_EVENT)).all()
    assert [m.payload["vehicleId"] for m in ended] == [str(held.vehicle_id)]


def test_a_plate_recorded_on_the_other_car_today_moves_tomorrow(db_session, dealership):
    held = _held(db_session, dealership, valid_from=swiss_today())

    assigned = _assign(db_session, dealership, answer=PlateAnswer(move_from=[_ref(held)]))

    db_session.refresh(held)
    [row] = _plates(db_session, assigned.vehicle_id)
    assert (held.valid_to, row.valid_from) == (swiss_today(), swiss_today() + A_DAY)


def test_a_car_whose_plate_ends_the_day_it_began_carries_it_again_from_tomorrow_once(db_session, dealership):
    """KAN-1664: what the register has for it is over tonight, so a VIN typed again records the plate, one
    assignment however often the car is typed that day."""

    held = _held(db_session, dealership, valid_from=swiss_today(), valid_to=swiss_today())
    vin = db_session.get(VehicleMdm, held.vehicle_id).vin

    _assign(db_session, dealership, vin=vin)
    _assign(db_session, dealership, vin=vin)

    [ended, carried] = sorted(_plates(db_session, held.vehicle_id), key=lambda row: row.valid_from)
    assert (ended.id, ended.valid_to, ended.version) == (held.id, swiss_today(), held.version)
    assert (carried.valid_from, carried.valid_to, carried.source) == (
        swiss_today() + A_DAY, None, PlateSource.WORKSHOP_BEFORE_VIN
    )


@pytest.mark.parametrize("valid_to", [0, 5], ids=["ends_today", "ends_later"])
def test_a_plate_the_register_ends_on_a_known_day_is_not_prolonged(db_session, dealership, valid_to):
    """The car carries the plate today, as typed, and somebody entered when it gives it up."""

    held = _held(db_session, dealership, valid_to=swiss_today() + valid_to * A_DAY)

    _assign(db_session, dealership, vin=db_session.get(VehicleMdm, held.vehicle_id).vin)

    assert [row.id for row in _plates(db_session, held.vehicle_id)] == [held.id]


def test_a_car_that_gave_its_plate_to_another_from_tomorrow_does_not_take_it_back(db_session, dealership):
    held = _held(db_session, dealership, valid_from=swiss_today(), valid_to=swiss_today())
    other = _held(db_session, dealership, valid_from=swiss_today() + A_DAY)

    _assign(db_session, dealership, vin=db_session.get(VehicleMdm, held.vehicle_id).vin)

    assert [row.id for row in _plates(db_session, held.vehicle_id)] == [held.id]
    db_session.refresh(other)
    assert other.valid_to is None


def test_a_car_whose_own_assignment_leaves_today_is_asked_about_the_partner_and_joins_it_tomorrow(
    db_session, dealership
):
    partner = _held(db_session, dealership)
    own_car = _car(db_session)
    leaving = seed_plate(
        db_session, vehicle_id=own_car, group_id=dealership.dealer_group_id, plate=PLATE,
        valid_from=swiss_today(), valid_to=swiss_today(), wechselschild_with=partner,
    )
    vin = db_session.get(VehicleMdm, own_car).vin
    db_session.refresh(partner)

    with pytest.raises(ConflictError) as refused:
        _assign(db_session, dealership, vin=vin)
    assert [holder["plateId"] for holder in refused.value.details["holders"]] == [str(partner.id)]

    _assign(db_session, dealership, vin=vin, answer=PlateAnswer(wechselschild_with=_ref(partner)))

    [first, second] = sorted(_plates(db_session, own_car), key=lambda row: row.valid_from)
    assert (first.id, second.valid_from, second.valid_to) == (leaving.id, swiss_today() + A_DAY, None)
    db_session.refresh(partner)
    assert (second.plate_group_id, partner.valid_to) == (partner.plate_group_id, None)


def test_a_wechselschild_stays_on_both_cars(db_session, dealership):
    held = _held(db_session, dealership)

    assigned = _assign(db_session, dealership, answer=PlateAnswer(wechselschild_with=_ref(held)))

    db_session.refresh(held)
    [row] = _plates(db_session, assigned.vehicle_id)
    assert (held.valid_to, row.valid_to) == (None, None)
    assert row.plate_group_id is not None and row.plate_group_id == held.plate_group_id
    assert held.is_interchangeable and row.is_interchangeable


def test_a_wechselschild_already_on_two_cars_takes_no_third(db_session, dealership):
    held = _held(db_session, dealership)
    seed_plate(
        db_session, vehicle_id=_car(db_session), group_id=dealership.dealer_group_id, plate=PLATE,
        wechselschild_with=held,
    )
    db_session.refresh(held)
    vin = unique_vin()

    with pytest.raises(ConflictError) as refused:
        _assign(db_session, dealership, vin=vin, answer=PlateAnswer(wechselschild_with=_ref(held)))

    assert refused.value.details["reason"] == "plate_wechselschild_not_possible"
    assert db_session.scalar(select(func.count()).select_from(VehicleMdm).where(VehicleMdm.vin == vin)) == 0


def test_an_answer_to_an_older_version_is_refused_and_both_answers_at_once_too(db_session, dealership):
    held = _held(db_session, dealership)

    with pytest.raises(ConflictError) as stale:
        _assign(db_session, dealership, answer=PlateAnswer(move_from=[PlateVersionRef(held.id, held.version + 1)]))
    assert "currentVersion" in stale.value.details
    with pytest.raises(UnprocessableEntityError) as both:
        _assign(db_session, dealership, answer=PlateAnswer(move_from=[_ref(held)], wechselschild_with=_ref(held)))
    assert both.value.details["reason"] == "plate_move_and_wechselschild"


def test_a_plate_that_goes_to_another_car_later_is_recorded_up_to_the_day_before(db_session, dealership):
    delivery = swiss_today() + dt.timedelta(days=10)
    _held(db_session, dealership, valid_from=delivery)

    assigned = _assign(db_session, dealership)

    [row] = _plates(db_session, assigned.vehicle_id)
    assert (row.valid_from, row.valid_to) == (swiss_today(), delivery - A_DAY)


def test_an_assignment_that_ended_is_nobodys_question(db_session, dealership):
    _held(db_session, dealership, valid_to=swiss_today() - A_DAY)

    assigned = _assign(db_session, dealership)

    assert len(_plates(db_session, assigned.vehicle_id)) == 1


@pytest.mark.skipif(not os.environ.get("DMS_TEST_DATABASE_URL"), reason="advisory locks are Postgres-only")
def test_the_vin_and_a_recording_of_the_same_plate_on_the_same_car_never_deadlock(
    db_session, engine, dealership, monkeypatch
):
    """The register takes the plate's lock, then the car's, then writes the group's row of the car
    (KAN-1339, KAN-1112); the VIN entered at the desk takes them in the same order. The recording pauses between the two while the
    VIN starts: the VIN waits for the plate and then finds it recorded, neither is aborted."""

    car = db_session.get(VehicleMdm, _car(db_session))
    vin, car_id, group_id, tenant_id = car.vin, car.id, dealership.dealer_group_id, dealership.id
    config_id = _record_configuration(db_session, tenant_id, plate="zh 942.001").id
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    inside, release = threading.Event(), threading.Event()
    errors: list[Exception] = []
    real_note = plate_service.group_vehicle.note_group_knows

    def pausing_note(db, **kwargs):
        if threading.current_thread().name == "register" and not inside.is_set():
            inside.set()
            hold_until_released(release)
        return real_note(db, **kwargs)

    monkeypatch.setattr(plate_service.group_vehicle, "note_group_knows", pausing_note)

    def run(work):
        with factory() as session:
            try:
                work(session)
                session.commit()
            except Exception as exc:  # noqa: BLE001 - told by the assertion below
                session.rollback()
                errors.append(exc)

    def register(session):
        plate_service.record_plate(
            session, vehicle_id=car_id, group_id=group_id, recording_tenant_id=tenant_id, actor_id=None,
            plate=PLATE, canton="ZH", valid_from=swiss_today(),
        )

    def desk(session):
        public.assign_vin_to_record_configuration(
            session, tenant_id=tenant_id, group_id=group_id, configuration_id=config_id, vin=vin,
            actor_id=uuid.uuid4(), plate_answer=None,
        )

    first = threading.Thread(target=run, args=(register,), name="register")
    second = threading.Thread(target=run, args=(desk,), name="desk")
    first.start()
    try:
        wait_until_paused(inside, first, errors, "the recording never reached the group's row")
        second.start()
        wait_until_a_backend_waits_on_a_lock(engine, "the VIN never waited for the plate's lock")
    finally:
        release.set()
        first.join(timeout=LOCK_WAIT_SECONDS)
        if second.ident is not None:
            second.join(timeout=LOCK_WAIT_SECONDS)
    assert not first.is_alive() and not second.is_alive()

    assert errors == []
    db_session.expire_all()
    assert db_session.get(VehicleConfiguration, config_id).vehicle_id == car_id
    assert len(_plates(db_session, car_id)) == 1
