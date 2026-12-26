"""KAN-935 PR-1 (ruling 234): a VIN entered wrongly in the workshop is corrected — Vehicle's half.

`vehicle.public.correct_record_configuration_vin` relinks the `record` configuration a workshop
order names from the wrong car's record to the corrected car's, compare-and-set, and
`revert_record_configuration_vin_correction` takes that back. The mileages the stays recorded
follow the workshop's fact, whatever order the facts arrive in (`services/service_stay_readings.py`).
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from sqlalchemy import func, select

from app.core.audit_model import AuditEvent
from app.core.base import utcnow
from app.core.errors import ConflictError, NotFoundError, UnprocessableEntityError
from app.core.outbox_model import OutboxMessage
from app.vehicle import public
from app.vehicle.consumers import (
    handle_stay_arrived_message,
    handle_stay_departed_message,
    handle_stay_vehicle_identified_message,
)
from app.vehicle.models.configuration import VehicleConfiguration
from app.vehicle.models.stock_holding import VehicleStockHolding
from app.vehicle.models.vehicle_history import OdometerSource, ServiceStayMoment, VehicleOdometerReading
from app.vehicle.models.vehicle_mdm import VehicleMdm
from app.vehicle.services import vehicle_mdm as vehicle_mdm_service
from app.vehicle.services.vehicle_history import record_odometer_reading
from tests.cross_context.test_configurator_hosts import _build_configuration, _dealership, _record_configuration
from tests.postgres_only import NEEDS_ITS_OWN_CONNECTION
from tests.vin_support import unique_vin

pytestmark = NEEDS_ITS_OWN_CONNECTION

REASON = "VIN vom falschen Ausweis abgetippt"


def _record(db_session, vin: str | None = None) -> VehicleMdm:
    record = vehicle_mdm_service.create_vehicle_mdm(db_session, vin=vin or unique_vin(), catalogue_variant_id=None)
    db_session.commit()
    return record


def _entered(db_session):
    """A record configuration whose VIN was entered: (Betrieb, configuration id, the assignment)."""

    dealership = _dealership(db_session)
    config = _record_configuration(db_session, dealership.id)
    assigned = public.assign_vin_to_record_configuration(
        db_session, tenant_id=dealership.id, group_id=dealership.dealer_group_id, configuration_id=config.id,
        vin=unique_vin(), actor_id=None,
    )
    return dealership.id, config.id, assigned


def _correct(db_session, tenant_id, configuration_id, from_vehicle_id, vin, actor_id=None):
    return public.correct_record_configuration_vin(
        db_session, tenant_id=tenant_id, configuration_id=configuration_id, from_vehicle_id=from_vehicle_id,
        new_vin=vin, reason=REASON, actor_id=actor_id,
    )


def _row(db_session, configuration_id) -> VehicleConfiguration:
    db_session.expire_all()
    return db_session.get(VehicleConfiguration, configuration_id)


def _updates(db_session, configuration_id) -> int:
    return db_session.scalar(
        select(func.count()).select_from(OutboxMessage)
        .where(OutboxMessage.event_type == "configuration.updated", OutboxMessage.aggregate_id == configuration_id)
    )


def test_the_configuration_moves_to_the_corrected_cars_record(db_session):
    tenant_id, configuration_id, wrong = _entered(db_session)
    before = _row(db_session, configuration_id).version
    stated = _updates(db_session, configuration_id)
    vin, actor = unique_vin(), uuid.uuid4()

    corrected = _correct(db_session, tenant_id, configuration_id, wrong.vehicle_id, f" {vin.lower()} ", actor)

    row = _row(db_session, configuration_id)
    record = db_session.scalars(select(VehicleMdm).where(VehicleMdm.vin == vin)).one()
    assert (corrected.vin, corrected.vehicle_id, corrected.written) == (vin, record.id, True)
    assert (corrected.previous_vin, corrected.previous_vehicle_id) == (wrong.vin, wrong.vehicle_id)
    assert (row.vin, row.vehicle_id, row.vehicle_label) == (vin, record.id, record.vehicle_number)
    assert row.version == before + 1
    audit = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_id == configuration_id, AuditEvent.action == "vin_corrected")
    ).one()
    assert (audit.reason, audit.actor_id, audit.tenant_id) == (REASON, actor, tenant_id)
    assert audit.before == {"vin": wrong.vin, "vehicleId": str(wrong.vehicle_id)}
    assert audit.after == {"vin": vin, "vehicleId": str(record.id)}
    assert _updates(db_session, configuration_id) == stated + 1
    # The record the VIN was typed for wrongly is another car's: untouched.
    assert db_session.get(VehicleMdm, wrong.vehicle_id).vin == wrong.vin


def test_a_registered_car_is_found_and_a_second_call_writes_nothing(db_session):
    tenant_id, configuration_id, wrong = _entered(db_session)
    existing = _record(db_session)
    vin, existing_id = existing.vin, existing.id
    first = _correct(db_session, tenant_id, configuration_id, wrong.vehicle_id, vin)
    version = _row(db_session, configuration_id).version

    again = _correct(db_session, tenant_id, configuration_id, wrong.vehicle_id, vin)

    assert (first.vehicle_id, first.written) == (existing_id, True)
    assert (again.vehicle_id, again.written) == (existing_id, False)
    assert _row(db_session, configuration_id).version == version


def test_the_same_vin_is_no_correction(db_session):
    tenant_id, configuration_id, wrong = _entered(db_session)

    with pytest.raises(UnprocessableEntityError) as refused:
        _correct(db_session, tenant_id, configuration_id, wrong.vehicle_id, wrong.vin)

    assert refused.value.details["reason"] == "vin_unchanged"


def test_a_configuration_that_left_the_wrong_record_already_is_refused_naming_its_vin(db_session):
    """Compare-and-set: Vehicle's half of an earlier correction stands, the orders did not follow."""

    tenant_id, configuration_id, wrong = _entered(db_session)
    half_done = _correct(db_session, tenant_id, configuration_id, wrong.vehicle_id, unique_vin())
    third = unique_vin()

    with pytest.raises(ConflictError) as refused:
        _correct(db_session, tenant_id, configuration_id, wrong.vehicle_id, third)

    assert refused.value.details["reason"] == "configuration_vin_correction_unfinished"
    assert refused.value.details["vin"] == half_done.vin
    assert _row(db_session, configuration_id).vin == half_done.vin
    assert db_session.scalar(select(func.count()).select_from(VehicleMdm).where(VehicleMdm.vin == third)) == 0


def test_a_wrong_record_merged_since_is_followed(db_session):
    tenant_id, configuration_id, wrong = _entered(db_session)
    survivor = _record(db_session).id
    db_session.get(VehicleMdm, wrong.vehicle_id).merged_into_vehicle_id = survivor
    db_session.commit()

    corrected = _correct(db_session, tenant_id, configuration_id, wrong.vehicle_id, unique_vin())

    assert (corrected.written, corrected.previous_vehicle_id) == (True, survivor)


def test_a_vin_held_by_a_car_in_this_betriebs_stock_is_refused(db_session):
    tenant_id, configuration_id, wrong = _entered(db_session)
    record = _record(db_session)
    vin = record.vin
    db_session.add(VehicleStockHolding(
        tenant_id=tenant_id, stock_item_id=uuid.uuid4(), stock_number="L-935", vehicle_id=record.id,
    ))
    db_session.commit()

    with pytest.raises(ConflictError) as refused:
        _correct(db_session, tenant_id, configuration_id, wrong.vehicle_id, vin)

    assert refused.value.details["reason"] == "vin_already_in_stock"
    assert refused.value.details["stockNumber"] == "L-935"
    assert _row(db_session, configuration_id).vin == wrong.vin


def test_another_betriebs_stock_is_no_obstacle_and_is_not_named(db_session):
    tenant_id, configuration_id, wrong = _entered(db_session)
    record = _record(db_session)
    vin, record_id = record.vin, record.id
    db_session.add(VehicleStockHolding(
        tenant_id=_dealership(db_session).id, stock_item_id=uuid.uuid4(), stock_number="X-1", vehicle_id=record_id,
    ))
    db_session.commit()

    assert _correct(db_session, tenant_id, configuration_id, wrong.vehicle_id, vin).vehicle_id == record_id


def test_a_vin_naming_a_merged_record_is_refused(db_session):
    tenant_id, configuration_id, wrong = _entered(db_session)
    survivor, duplicate = _record(db_session), _record(db_session)
    vin = duplicate.vin
    duplicate.merged_into_vehicle_id = survivor.id
    db_session.commit()

    with pytest.raises(ConflictError) as refused:
        _correct(db_session, tenant_id, configuration_id, wrong.vehicle_id, vin)

    assert refused.value.details["reason"] == "vin_names_merged_vehicle"
    assert _row(db_session, configuration_id).vin == wrong.vin


@pytest.mark.parametrize(
    ("vin", "reason"),
    [
        ("WVWZZZ1KZ", "chassis_number_requires_pre_1981_registration"),
        ("WVWZZZ1KZAW00000-#", "vin_invalid"),
    ],
)
def test_the_new_vin_is_judged_as_the_arrival_judges_it(db_session, vin, reason):
    tenant_id, configuration_id, wrong = _entered(db_session)

    with pytest.raises(UnprocessableEntityError) as refused:
        _correct(db_session, tenant_id, configuration_id, wrong.vehicle_id, vin)

    assert refused.value.details["reason"] == reason


def test_a_pre_1981_car_is_corrected_to_its_chassis_number_and_back(db_session):
    tenant_id, configuration_id, wrong = _entered(db_session)
    _row(db_session, configuration_id).first_registration_date = dt.date(1972, 5, 1)
    db_session.commit()
    number = uuid.uuid4().hex[:9].upper()

    corrected = _correct(db_session, tenant_id, configuration_id, wrong.vehicle_id, number)

    row = _row(db_session, configuration_id)
    assert (row.vin, row.vehicle_id) == (number, corrected.vehicle_id)
    assert corrected.vehicle_id != wrong.vehicle_id
    # …and the other way round: from the chassis number, reverted to it.
    back = _correct(db_session, tenant_id, configuration_id, corrected.vehicle_id, unique_vin())
    assert public.revert_record_configuration_vin_correction(
        db_session, tenant_id=tenant_id, corrected=back, reason="test", actor_id=None
    )
    row = _row(db_session, configuration_id)
    assert (row.vin, row.vehicle_id) == (number, corrected.vehicle_id)


def test_another_betriebs_configuration_is_a_404(db_session):
    _tenant_id, configuration_id, wrong = _entered(db_session)

    with pytest.raises(NotFoundError):
        _correct(db_session, _dealership(db_session).id, configuration_id, wrong.vehicle_id, unique_vin())


def test_a_configuration_built_for_an_offer_is_refused(db_session):
    dealership = _dealership(db_session)
    config = _build_configuration(db_session, dealership.id)

    with pytest.raises(UnprocessableEntityError) as refused:
        _correct(db_session, dealership.id, config.id, _record(db_session).id, unique_vin())

    assert refused.value.details["reason"] == "configuration_mode_not_allowed"


# --- the compensation ---------------------------------------------------------------------------------


def test_the_revert_puts_the_old_vin_and_record_back_once(db_session):
    tenant_id, configuration_id, wrong = _entered(db_session)
    corrected = _correct(db_session, tenant_id, configuration_id, wrong.vehicle_id, unique_vin())

    def revert() -> bool:
        return public.revert_record_configuration_vin_correction(
            db_session, tenant_id=tenant_id, corrected=corrected, reason="the orders did not follow", actor_id=None
        )

    assert revert() is True
    row = _row(db_session, configuration_id)
    assert (row.vin, row.vehicle_id) == (wrong.vin, wrong.vehicle_id)
    version = row.version
    assert revert() is False  # compare-and-set: nothing of the correction is left to take back
    assert _row(db_session, configuration_id).version == version
    assert db_session.scalar(
        select(AuditEvent.reason).where(
            AuditEvent.entity_id == configuration_id, AuditEvent.action == "vin_correction_reverted"
        )
    ) == "the orders did not follow"


def test_the_revert_leaves_a_later_correction_alone(db_session):
    tenant_id, configuration_id, wrong = _entered(db_session)
    first = _correct(db_session, tenant_id, configuration_id, wrong.vehicle_id, unique_vin())
    second = _correct(db_session, tenant_id, configuration_id, first.vehicle_id, unique_vin())

    assert not public.revert_record_configuration_vin_correction(
        db_session, tenant_id=tenant_id, corrected=first, reason="late", actor_id=None
    )
    assert _row(db_session, configuration_id).vin == second.vin


def test_a_call_that_wrote_nothing_is_not_reverted(db_session):
    """The state before a retried call was the half-done one: it is not the retry's to undo."""

    tenant_id, configuration_id, wrong = _entered(db_session)
    vin = unique_vin()
    _correct(db_session, tenant_id, configuration_id, wrong.vehicle_id, vin)
    again = _correct(db_session, tenant_id, configuration_id, wrong.vehicle_id, vin)

    assert not public.revert_record_configuration_vin_correction(
        db_session, tenant_id=tenant_id, corrected=again, reason="retry", actor_id=None
    )
    assert _row(db_session, configuration_id).vin == vin


# --- the mileages the stays recorded -----------------------------------------------------------------


class Stay:
    """A stay's facts as Aftersales states them, each with its moment."""

    def __init__(self, tenant_id: uuid.UUID) -> None:
        self.id, self.tenant_id, self.start = uuid.uuid4(), tenant_id, utcnow()

    def fact(self, kind: str, minute: int, vehicle_id, *, corrected_from=None, departed: bool = False):
        return OutboxMessage(
            id=uuid.uuid4(),
            event_type=f"aftersales.service_stay.{kind}",
            tenant_id=self.tenant_id,
            producer="aftersales",
            aggregate_type="service_stay",
            aggregate_id=self.id,
            occurred_at=self.start + dt.timedelta(minutes=minute),
            payload={
                "stayId": str(self.id),
                "vehicleId": str(vehicle_id) if vehicle_id else None,
                "arrivedOn": "2026-12-20",
                "arrivalMileage": 42_000,
                "departedOn": "2026-12-22" if departed else None,
                "departureMileage": 42_100 if departed else None,
                "correctedFromVehicleId": str(corrected_from) if corrected_from else None,
            },
        )


def _readings(db_session, vehicle_id) -> list[tuple[int, dt.date]]:
    db_session.flush()
    return sorted(
        (row.value, row.reading_date)
        for row in db_session.scalars(
            select(VehicleOdometerReading).where(VehicleOdometerReading.vehicle_id == vehicle_id)
        )
    )


ARRIVAL = (42_000, dt.date(2026, 12, 20))
DEPARTURE = (42_100, dt.date(2026, 12, 22))


def test_the_correction_moves_both_mileages_of_the_stay_and_no_other(db_session):
    tenant_id = _dealership(db_session).id
    wrong, right = _record(db_session).id, _record(db_session).id
    stay, other = Stay(tenant_id), Stay(tenant_id)
    handle_stay_arrived_message(db_session, other.fact("arrived", 0, wrong))
    handle_stay_arrived_message(db_session, stay.fact("arrived", 1, wrong))
    handle_stay_departed_message(db_session, stay.fact("departed", 2, wrong, departed=True))
    assert _readings(db_session, wrong) == [ARRIVAL, ARRIVAL, DEPARTURE]

    handle_stay_vehicle_identified_message(
        db_session, stay.fact("vehicle_identified", 3, right, corrected_from=wrong, departed=True)
    )

    assert _readings(db_session, right) == [ARRIVAL, DEPARTURE]
    assert _readings(db_session, wrong) == [ARRIVAL]  # the other stay's: that car really came
    moved = db_session.scalars(
        select(AuditEvent).where(AuditEvent.action == "moved_on_vin_correction", AuditEvent.tenant_id == tenant_id)
    ).all()
    assert len(moved) == 2
    assert {(a.before["vehicleId"], a.after["vehicleId"]) for a in moved} == {(str(wrong), str(right))}


@pytest.mark.parametrize("order", [(0, 1, 2), (2, 1, 0), (1, 2, 0), (2, 0, 1), (0, 2, 1), (1, 0, 2)])
def test_the_facts_of_a_stay_end_the_same_in_any_order(db_session, order):
    tenant_id = _dealership(db_session).id
    wrong, right = _record(db_session).id, _record(db_session).id
    stay = Stay(tenant_id)
    facts = [
        (handle_stay_arrived_message, stay.fact("arrived", 0, wrong)),
        (handle_stay_departed_message, stay.fact("departed", 1, wrong, departed=True)),
        (handle_stay_vehicle_identified_message,
         stay.fact("vehicle_identified", 2, right, corrected_from=wrong, departed=True)),
    ]

    for index in order:
        handler, message = facts[index]
        handler(db_session, message)

    assert _readings(db_session, right) == [ARRIVAL, DEPARTURE]
    assert _readings(db_session, wrong) == []


def test_two_corrections_delivered_the_wrong_way_round_end_on_the_last_car(db_session):
    tenant_id = _dealership(db_session).id
    first, second, third = (_record(db_session).id for _ in range(3))
    stay = Stay(tenant_id)
    handle_stay_vehicle_identified_message(db_session, stay.fact("vehicle_identified", 0, first))
    handle_stay_vehicle_identified_message(
        db_session, stay.fact("vehicle_identified", 2, third, corrected_from=second)
    )
    handle_stay_vehicle_identified_message(
        db_session, stay.fact("vehicle_identified", 1, second, corrected_from=first)
    )

    assert [_readings(db_session, car) for car in (first, second, third)] == [[], [], [ARRIVAL]]


def test_a_reading_recorded_before_the_stay_was_kept_is_found_by_day_and_value(db_session):
    tenant_id = _dealership(db_session).id
    wrong, right = _record(db_session).id, _record(db_session).id
    old = {"vehicle_id": wrong, "value": 42_000, "reading_date": ARRIVAL[1], "commit": False}
    mine = record_odometer_reading(db_session, source=OdometerSource.SERVICE_VISIT, recording_tenant_id=tenant_id, **old)
    record_odometer_reading(db_session, source=OdometerSource.SERVICE_VISIT, recording_tenant_id=uuid.uuid4(), **old)
    record_odometer_reading(db_session, source=OdometerSource.MANUAL, recording_tenant_id=tenant_id, **old)
    stay = Stay(tenant_id)

    handle_stay_vehicle_identified_message(
        db_session, stay.fact("vehicle_identified", 0, right, corrected_from=wrong)
    )

    db_session.refresh(mine)
    assert (mine.vehicle_id, mine.service_stay_id, mine.service_stay_moment) == (
        right, stay.id, ServiceStayMoment.ARRIVAL
    )
    assert _readings(db_session, right) == [ARRIVAL]
    assert _readings(db_session, wrong) == [ARRIVAL, ARRIVAL]  # another Betrieb's, and one typed by hand


def test_a_moved_reading_is_judged_against_the_corrected_cars_own_history(db_session):
    tenant_id = _dealership(db_session).id
    wrong, right = _record(db_session).id, _record(db_session).id
    for vehicle_id, value, day in (
        (wrong, 10_000, dt.date(2026, 1, 1)),
        (right, 90_000, dt.date(2026, 1, 1)),
    ):
        record_odometer_reading(
            db_session, vehicle_id=vehicle_id, value=value, reading_date=day, source=OdometerSource.MANUAL,
            recording_tenant_id=tenant_id, commit=False,
        )
    stay = Stay(tenant_id)
    handle_stay_arrived_message(db_session, stay.fact("arrived", 0, wrong))
    reading = db_session.scalars(
        select(VehicleOdometerReading).where(VehicleOdometerReading.service_stay_id == stay.id)
    ).one()
    assert reading.implausible is False

    handle_stay_vehicle_identified_message(
        db_session, stay.fact("vehicle_identified", 1, right, corrected_from=wrong)
    )

    db_session.refresh(reading)
    assert (reading.vehicle_id, reading.implausible) == (right, True)


def _typed(db_session, tenant_id, vehicle_id, value: int, day: dt.date) -> VehicleOdometerReading:
    return record_odometer_reading(
        db_session, vehicle_id=vehicle_id, value=value, reading_date=day, source=OdometerSource.MANUAL,
        recording_tenant_id=tenant_id, commit=False,
    )


def _flag_audits(db_session, reading) -> list[AuditEvent]:
    return list(db_session.scalars(
        select(AuditEvent).where(
            AuditEvent.entity_id == reading.id, AuditEvent.action == "flag_cleared_on_vin_correction"
        )
    ))


def test_a_reading_flagged_only_against_the_moved_mileage_loses_its_flag(db_session):
    """«Unplausibel» was said against a mileage that was never this car's. Another Betrieb's reading too:
    the reading is the car's, the audit is the Betrieb's that recorded it."""

    tenant_id, other_tenant_id = _dealership(db_session).id, _dealership(db_session).id
    wrong, right = _record(db_session).id, _record(db_session).id
    stay = Stay(tenant_id)
    handle_stay_arrived_message(db_session, stay.fact("arrived", 0, wrong))
    same_day = _typed(db_session, tenant_id, wrong, 30_000, ARRIVAL[1])
    # After the departure's mileage too, which is moved second: cleared once neither is on the car.
    handle_stay_departed_message(db_session, stay.fact("departed", 1, wrong, departed=True))
    later = _typed(db_session, other_tenant_id, wrong, 30_500, dt.date(2026, 12, 23))
    assert (same_day.implausible, later.implausible) == (True, True)

    handle_stay_vehicle_identified_message(
        db_session, stay.fact("vehicle_identified", 2, right, corrected_from=wrong, departed=True)
    )

    for reading, recorded_by in ((same_day, tenant_id), (later, other_tenant_id)):
        db_session.refresh(reading)
        assert (reading.vehicle_id, reading.implausible) == (wrong, False)
        [audit] = _flag_audits(db_session, reading)
        assert (audit.tenant_id, audit.before, audit.after["implausible"]) == (recorded_by, {"implausible": True}, False)


def test_a_reading_below_another_mileage_of_its_own_car_keeps_its_flag(db_session):
    tenant_id = _dealership(db_session).id
    wrong, right = _record(db_session).id, _record(db_session).id
    _typed(db_session, tenant_id, wrong, 35_000, dt.date(2026, 1, 1))
    stay = Stay(tenant_id)
    handle_stay_arrived_message(db_session, stay.fact("arrived", 0, wrong))
    below = _typed(db_session, tenant_id, wrong, 30_000, dt.date(2026, 12, 21))
    plausible = _typed(db_session, tenant_id, wrong, 31_000, dt.date(2026, 12, 22))  # above `below`
    assert (below.implausible, plausible.implausible) == (True, False)

    handle_stay_vehicle_identified_message(
        db_session, stay.fact("vehicle_identified", 1, right, corrected_from=wrong)
    )

    for reading, implausible in ((below, True), (plausible, False)):
        db_session.refresh(reading)
        assert reading.implausible is implausible
        assert _flag_audits(db_session, reading) == []


def test_a_moved_reading_below_another_of_its_own_day_keeps_its_flag(db_session):
    """Two stays corrected: ours came to this car, and what is above it there was recorded after it."""

    tenant_id = _dealership(db_session).id
    car, elsewhere, right = (_record(db_session).id for _ in range(3))
    leaving, ours = Stay(tenant_id), Stay(tenant_id)
    first, moved_here = (
        ours.fact("arrived", 1, elsewhere),
        ours.fact("vehicle_identified", 2, car, corrected_from=elsewhere),
    )
    for fact in (first, moved_here):
        fact.payload["arrivalMileage"] = 30_000
    handle_stay_arrived_message(db_session, leaving.fact("arrived", 0, car))
    handle_stay_arrived_message(db_session, first)
    _typed(db_session, tenant_id, car, 50_000, dt.date(2026, 12, 19))
    handle_stay_vehicle_identified_message(db_session, moved_here)
    reading = db_session.scalars(
        select(VehicleOdometerReading).where(VehicleOdometerReading.service_stay_id == ours.id)
    ).one()
    assert (reading.vehicle_id, reading.implausible) == (car, True)

    handle_stay_vehicle_identified_message(
        db_session, leaving.fact("vehicle_identified", 3, right, corrected_from=car)
    )

    db_session.refresh(reading)
    assert reading.implausible is True
    assert _readings(db_session, right) == [ARRIVAL]
