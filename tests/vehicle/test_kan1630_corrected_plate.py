"""KAN-1630 (ADR-441, ADR-447): «VIN korrigieren» takes the plate along that the wrong VIN put into the
group's register, and `revert_record_configuration_vin_correction` puts it back.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from sqlalchemy import select

from app.core.audit_model import AuditEvent
from app.core.outbox_model import OutboxMessage
from app.vehicle import public
from app.vehicle.models.plate import PlateSource, VehiclePlate
from app.vehicle.models.vehicle_mdm import VehicleMdm
from app.vehicle.public import PlateAnswer, PlateVersionRef
from app.vehicle.services import vehicle_mdm as vehicle_mdm_service
from app.vehicle.services.merge import merge_vehicles
from app.vehicle.services.plate import end_plate, swiss_today
from tests.cross_context.test_configurator_hosts import _dealership, _record_configuration
from tests.plate_support import seed_plate
from tests.postgres_only import NEEDS_ITS_OWN_CONNECTION
from tests.vin_support import unique_vin

pytestmark = NEEDS_ITS_OWN_CONNECTION

PLATE = "ZH 163001"
REASON = "VIN vom falschen Ausweis abgetippt"
A_DAY = dt.timedelta(days=1)


@pytest.fixture()
def dealership(db_session):
    return _dealership(db_session)


def _car(db_session) -> VehicleMdm:
    record = vehicle_mdm_service.create_vehicle_mdm(db_session, vin=unique_vin(), catalogue_variant_id=None)
    db_session.commit()
    return record


def _entered(db_session, dealership, *, typed="zh 163.001", vin=None, answer=None):
    config = _record_configuration(db_session, dealership.id, plate=typed)
    assigned = public.assign_vin_to_record_configuration(
        db_session, tenant_id=dealership.id, group_id=dealership.dealer_group_id, configuration_id=config.id,
        vin=vin or unique_vin(), actor_id=uuid.uuid4(), plate_answer=answer,
    )
    db_session.expire_all()
    return assigned


def _correct(db_session, dealership, wrong, vin):
    corrected = public.correct_record_configuration_vin(
        db_session, tenant_id=dealership.id, configuration_id=wrong.configuration_id,
        from_vehicle_id=wrong.vehicle_id, new_vin=vin, reason=REASON, actor_id=uuid.uuid4(),
    )
    db_session.expire_all()
    return corrected


def _plates(db_session, vehicle_id) -> list[VehiclePlate]:
    return list(
        db_session.scalars(
            select(VehiclePlate).where(VehiclePlate.vehicle_id == vehicle_id).order_by(VehiclePlate.valid_from)
        )
    )


def _facts(db_session, plate_id) -> list[tuple[str, str]]:
    rows = db_session.scalars(
        select(OutboxMessage).where(OutboxMessage.aggregate_id == plate_id).order_by(OutboxMessage.id)
    )
    return [(row.event_type, row.payload["vehicleId"]) for row in rows]


def test_the_plate_moves_with_the_corrected_vin_today_and_is_audited(db_session, dealership):
    wrong = _entered(db_session, dealership)
    [recorded] = _plates(db_session, wrong.vehicle_id)
    plate_id, since = recorded.id, recorded.valid_from

    corrected = _correct(db_session, dealership, wrong, unique_vin())

    assert _plates(db_session, wrong.vehicle_id) == []  # never the wrong car's, not even until midnight
    [row] = _plates(db_session, corrected.vehicle_id)
    assert (row.id, row.plate, row.valid_from, row.valid_to) == (plate_id, PLATE, since, None)
    assert row.source is PlateSource.WORKSHOP_BEFORE_VIN
    [audit] = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_id == plate_id, AuditEvent.action == "plate_vehicle_corrected")
    )
    assert (audit.before["vehicleId"], audit.after["vehicleId"]) == (str(wrong.vehicle_id), str(corrected.vehicle_id))
    assert audit.reason == REASON
    assert _facts(db_session, plate_id)[-2:] == [
        (public.PLATE_ENDED_EVENT, str(wrong.vehicle_id)),
        (public.PLATE_RECORDED_EVENT, str(corrected.vehicle_id)),
    ]
    # Of the two only the audit row names the plate (KAN-1169, Anto, 24.12.2026); a fact never does (ADR-039).
    for fact in db_session.scalars(select(OutboxMessage).where(OutboxMessage.aggregate_id == plate_id)):
        assert "163001" not in str(fact.payload)


def test_a_second_correction_takes_the_same_plate_along(db_session, dealership):
    wrong = _entered(db_session, dealership)
    first = _correct(db_session, dealership, wrong, unique_vin())

    second = _correct(db_session, dealership, first, unique_vin())

    assert _plates(db_session, first.vehicle_id) == []
    assert [row.plate for row in _plates(db_session, second.vehicle_id)] == [PLATE]


def test_the_car_the_plate_was_taken_from_gets_it_back_without_a_gap(db_session, dealership):
    """The customer's known car has the plate; its VIN is typed wrong and the plate moves to another car."""

    known = _car(db_session)
    known_id, vin = known.id, known.vin
    held = seed_plate(
        db_session, vehicle_id=known_id, group_id=dealership.dealer_group_id, plate=PLATE,
        valid_from=swiss_today() - 30 * A_DAY,
    )
    answer = PlateAnswer(move_from=(PlateVersionRef(held.id, held.version),))
    wrong = _entered(db_session, dealership, answer=answer)

    _correct(db_session, dealership, wrong, vin)

    assert _plates(db_session, wrong.vehicle_id) == []
    assert [(row.valid_from, row.valid_to) for row in _plates(db_session, known_id)] == [
        (swiss_today() - 30 * A_DAY, swiss_today() - A_DAY),
        (swiss_today(), None),
    ]


def test_a_corrected_car_that_carries_the_plate_by_itself_keeps_its_own_assignment(db_session, dealership):
    """A Wechselschild was answered at the entry, and the corrected VIN is the partner's."""

    partner = _car(db_session)
    partner_id, vin = partner.id, partner.vin
    held = seed_plate(
        db_session, vehicle_id=partner_id, group_id=dealership.dealer_group_id, plate=PLATE,
        valid_from=swiss_today() - 30 * A_DAY,
    )
    held_id = held.id
    wrong = _entered(
        db_session, dealership, answer=PlateAnswer(wechselschild_with=PlateVersionRef(held.id, held.version))
    )

    _correct(db_session, dealership, wrong, vin)

    assert [(row.id, row.valid_to) for row in _plates(db_session, partner_id)] == [(held_id, None)]
    [left] = _plates(db_session, wrong.vehicle_id)
    assert left.valid_to == swiss_today()  # it began today: the register ends an assignment by the day


@pytest.fixture()
def through_the_partner(db_session, dealership):
    """The entry answered «Wechselschild» with the partner's car, and the first correction named that car:
    it keeps its own assignment, the first car's ended today. Returns the entry and that correction."""

    partner = _car(db_session)
    vin = partner.vin
    held = seed_plate(
        db_session, vehicle_id=partner.id, group_id=dealership.dealer_group_id, plate=PLATE,
        valid_from=swiss_today() - 30 * A_DAY,
    )
    wrong = _entered(
        db_session, dealership, answer=PlateAnswer(wechselschild_with=PlateVersionRef(held.id, held.version))
    )
    return wrong, _correct(db_session, dealership, wrong, vin)


def _open(db_session, vehicle_id) -> list[tuple[str, dt.date | None]]:
    return [(row.plate, row.valid_to) for row in _plates(db_session, vehicle_id)]


def test_corrected_back_from_the_partner_the_first_car_has_the_plate_as_before(
    db_session, dealership, through_the_partner
):
    wrong, partner = through_the_partner
    first_vin = db_session.get(VehicleMdm, wrong.vehicle_id).vin

    back = _correct(db_session, dealership, partner, first_vin)

    assert back.vehicle_id == wrong.vehicle_id
    assert _open(db_session, wrong.vehicle_id) == [(PLATE, None)]
    assert _open(db_session, partner.vehicle_id) == [(PLATE, None)]


def test_corrected_on_from_the_partner_the_third_car_gets_the_plate(db_session, dealership, through_the_partner):
    wrong, partner = through_the_partner

    third = _correct(db_session, dealership, partner, unique_vin())

    assert _open(db_session, third.vehicle_id) == [(PLATE, None)]
    assert _plates(db_session, wrong.vehicle_id) == []
    assert _open(db_session, partner.vehicle_id) == [(PLATE, None)]


def test_corrected_on_from_the_partner_taken_back_and_done_again(db_session, dealership, through_the_partner):
    wrong, partner = through_the_partner
    third = _correct(db_session, dealership, partner, unique_vin())
    assert public.revert_record_configuration_vin_correction(
        db_session, tenant_id=dealership.id, corrected=third, reason="zurück", actor_id=None
    )
    db_session.expire_all()
    assert _open(db_session, wrong.vehicle_id) == [(PLATE, swiss_today())]

    again = _correct(db_session, dealership, partner, unique_vin())

    assert _open(db_session, again.vehicle_id) == [(PLATE, None)]


def test_a_plate_on_two_other_cars_by_now_is_not_taken_up_again(db_session, dealership, through_the_partner):
    """The register was changed after the correction: another car carries the plate beside the partner."""

    wrong, partner = through_the_partner
    another = _car(db_session)
    another_id = another.id
    [held] = _plates(db_session, partner.vehicle_id)
    seed_plate(
        db_session, vehicle_id=another_id, group_id=dealership.dealer_group_id, plate=PLATE,
        valid_from=swiss_today() + A_DAY, wechselschild_with=held,
    )

    third = _correct(db_session, dealership, partner, unique_vin())

    assert third.plate is None
    assert _plates(db_session, third.vehicle_id) == []  # a plate is on two cars at most
    assert _open(db_session, wrong.vehicle_id) == [(PLATE, swiss_today())]


def test_what_the_entry_did_not_record_stays_where_it_is(db_session, dealership):
    """The wrong car carries the plate in the register on purpose: the entry recorded nothing."""

    real = _car(db_session)
    real_id, vin = real.id, real.vin
    held = seed_plate(db_session, vehicle_id=real_id, group_id=dealership.dealer_group_id, plate=PLATE)
    held_id = held.id
    wrong = _entered(db_session, dealership, vin=vin)
    assert wrong.vehicle_id == real_id

    corrected = _correct(db_session, dealership, wrong, unique_vin())

    assert [(row.id, row.valid_to) for row in _plates(db_session, real_id)] == [(held_id, None)]
    assert _plates(db_session, corrected.vehicle_id) == []


def test_an_assignment_ended_since_moves_with_its_days(db_session, dealership):
    wrong = _entered(db_session, dealership)
    [row] = _plates(db_session, wrong.vehicle_id)
    end_plate(
        db_session, row=row, valid_to=swiss_today(), expected_version=row.version, actor_id=None, tenant_id=dealership.id
    )
    db_session.commit()

    corrected = _correct(db_session, dealership, wrong, unique_vin())

    [moved] = _plates(db_session, corrected.vehicle_id)
    assert (moved.valid_from, moved.valid_to) == (swiss_today(), swiss_today())


def test_taking_the_correction_back_puts_the_plate_back(db_session, dealership):
    wrong = _entered(db_session, dealership)
    corrected = _correct(db_session, dealership, wrong, unique_vin())

    assert public.revert_record_configuration_vin_correction(
        db_session, tenant_id=dealership.id, corrected=corrected, reason="zurück", actor_id=None
    )
    db_session.expire_all()

    assert _plates(db_session, corrected.vehicle_id) == []
    [row] = _plates(db_session, wrong.vehicle_id)
    assert (row.plate, row.valid_to) == (PLATE, None)
    # and the next correction finds it again
    again = _correct(db_session, dealership, wrong, unique_vin())
    assert [each.plate for each in _plates(db_session, again.vehicle_id)] == [PLATE]


def test_taking_the_correction_back_leaves_a_plate_changed_since_alone(db_session, dealership):
    wrong = _entered(db_session, dealership)
    corrected = _correct(db_session, dealership, wrong, unique_vin())
    [row] = _plates(db_session, corrected.vehicle_id)
    end_plate(
        db_session, row=row, valid_to=swiss_today(), expected_version=row.version, actor_id=None, tenant_id=dealership.id
    )
    db_session.commit()

    public.revert_record_configuration_vin_correction(
        db_session, tenant_id=dealership.id, corrected=corrected, reason="zurück", actor_id=None
    )
    db_session.expire_all()

    assert _plates(db_session, wrong.vehicle_id) == []
    assert [each.valid_to for each in _plates(db_session, corrected.vehicle_id)] == [swiss_today()]


def test_taking_the_correction_back_finds_the_survivor_of_a_wrong_record_merged_away(db_session, dealership):
    """Between the two halves of the correction the wrong record was merged into another one."""

    wrong = _entered(db_session, dealership)
    corrected = _correct(db_session, dealership, wrong, unique_vin())
    survivor = _car(db_session)
    survivor_id = survivor.id
    merge_vehicles(db_session, survivor_id=survivor_id, duplicate_id=wrong.vehicle_id, actor_id=uuid.uuid4())
    db_session.commit()

    assert public.revert_record_configuration_vin_correction(
        db_session, tenant_id=dealership.id, corrected=corrected, reason="zurück", actor_id=None
    )
    db_session.expire_all()

    assert _plates(db_session, wrong.vehicle_id) == []
    assert _open(db_session, survivor_id) == [(PLATE, None)]
