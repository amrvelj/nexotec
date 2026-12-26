"""KAN-862 PR-1 (ADR-242 (1), (4)): a car before its VIN gets its VIN.

`vehicle.public.assign_vin_to_record_configuration` — the `record` configuration a workshop
order names takes the VIN (normalised; ISO 3779, or a pre-1981 chassis number under KAN-353's rule)
and is linked to the car's record, found or created through `resolve_vehicle_mdm_by_vin` (a chassis
number's by number and make, KAN-535; the workshop's own tests cover that path), on Vehicle's own
sessions. The host `service_order` takes `record` only. Idempotent for the same number.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from sqlalchemy import func, select

from app.core.audit_model import AuditEvent
from app.core.errors import ConflictError, NotFoundError, UnprocessableEntityError
from app.core.outbox_model import OutboxMessage
from app.vehicle import public
from app.vehicle.models.catalogue import Brand
from app.vehicle.models.configuration import VehicleConfiguration
from app.vehicle.models.vehicle_mdm import VehicleMdm
from app.vehicle.services import vehicle_mdm as vehicle_mdm_service
from tests.cross_context.test_configurator_hosts import _build_configuration, _dealership, _record_configuration
from tests.postgres_only import NEEDS_ITS_OWN_CONNECTION
from tests.vin_support import unique_vin

pytestmark = NEEDS_ITS_OWN_CONNECTION


def _records(db_session, vin: str) -> int:
    return db_session.scalar(select(func.count()).select_from(VehicleMdm).where(VehicleMdm.vin == vin))


def _audits(db_session, configuration_id: uuid.UUID) -> list[str]:
    return list(
        db_session.scalars(
            select(AuditEvent.action).where(AuditEvent.entity_id == configuration_id).order_by(AuditEvent.created_at)
        )
    )


def test_the_vin_creates_the_record_and_links_the_configuration(db_session):
    dealership = _dealership(db_session)
    config = _record_configuration(db_session, dealership.id)
    vin = unique_vin()
    actor = uuid.uuid4()
    version = config.version

    assigned = public.assign_vin_to_record_configuration(
        db_session, tenant_id=dealership.id, group_id=dealership.dealer_group_id, configuration_id=config.id, vin=vin, actor_id=actor
    )

    db_session.expire_all()
    record = db_session.scalars(select(VehicleMdm).where(VehicleMdm.vin == vin)).one()
    row = db_session.get(VehicleConfiguration, config.id)
    assert (assigned.vehicle_id, assigned.vin, assigned.written) == (record.id, vin, True)
    assert assigned.vehicle_label == record.vehicle_number
    assert (row.vin, row.vehicle_id, row.vehicle_label, row.licence_plate) == (
        vin,
        record.id,
        record.vehicle_number,
        "ZH123456",
    )
    assert row.version == version + 1
    assert _audits(db_session, config.id)[-1] == "vin_assigned"
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(OutboxMessage)
            .where(OutboxMessage.event_type == "configuration.updated", OutboxMessage.aggregate_id == config.id)
        )
        >= 1
    )


def test_a_typed_vin_is_normalised(db_session):
    dealership = _dealership(db_session)
    config = _record_configuration(db_session, dealership.id)
    vin = unique_vin()
    typed = f" {vin[:8].lower()} {vin[8:]} "

    assigned = public.assign_vin_to_record_configuration(
        db_session, tenant_id=dealership.id, group_id=dealership.dealer_group_id, configuration_id=config.id, vin=typed, actor_id=None
    )

    assert assigned.vin == vin
    assert _records(db_session, vin) == 1


def test_a_car_already_registered_is_found_not_created(db_session):
    dealership = _dealership(db_session)
    vin = unique_vin()
    existing = vehicle_mdm_service.create_vehicle_mdm(db_session, vin=vin, catalogue_variant_id=None)
    db_session.commit()
    config = _record_configuration(db_session, dealership.id)

    assigned = public.assign_vin_to_record_configuration(
        db_session, tenant_id=dealership.id, group_id=dealership.dealer_group_id, configuration_id=config.id, vin=vin, actor_id=None
    )

    assert assigned.vehicle_id == existing.id
    assert _records(db_session, vin) == 1


def test_a_second_call_with_the_same_vin_writes_nothing(db_session):
    """ADR-242 (4): a retried Aftersales half finds the same record; no compensation is needed."""

    dealership = _dealership(db_session)
    config = _record_configuration(db_session, dealership.id)
    vin = unique_vin()
    first = public.assign_vin_to_record_configuration(
        db_session, tenant_id=dealership.id, group_id=dealership.dealer_group_id, configuration_id=config.id, vin=vin, actor_id=None
    )
    db_session.expire_all()
    version = db_session.get(VehicleConfiguration, config.id).version

    again = public.assign_vin_to_record_configuration(
        db_session, tenant_id=dealership.id, group_id=dealership.dealer_group_id, configuration_id=config.id, vin=vin.lower(), actor_id=None
    )

    db_session.expire_all()
    assert (again.vehicle_id, again.written) == (first.vehicle_id, False)
    assert db_session.get(VehicleConfiguration, config.id).version == version
    assert _audits(db_session, config.id).count("vin_assigned") == 1
    assert _records(db_session, vin) == 1


def test_a_vin_typed_on_the_configuration_without_a_record_is_linked(db_session):
    """A VIN the configurator stored before vehicle-mdm knew it (no link, ADR-070): the same VIN
    arriving now creates the record and links it."""

    dealership = _dealership(db_session)
    vin = unique_vin()
    config = _record_configuration(db_session, dealership.id, vin=vin)
    assert config.vehicle_id is None

    assigned = public.assign_vin_to_record_configuration(
        db_session, tenant_id=dealership.id, group_id=dealership.dealer_group_id, configuration_id=config.id, vin=vin, actor_id=None
    )

    assert assigned.written is True and assigned.vehicle_id is not None


def test_the_service_order_takes_record_mode_only(db_session):
    dealership = _dealership(db_session)
    config = _build_configuration(db_session, dealership.id)
    vin = unique_vin()

    with pytest.raises(UnprocessableEntityError) as refused:
        public.assign_vin_to_record_configuration(
            db_session, tenant_id=dealership.id, group_id=dealership.dealer_group_id, configuration_id=config.id, vin=vin, actor_id=None
        )

    assert refused.value.details["reason"] == "configuration_mode_not_allowed"
    assert refused.value.details["allowed"] == ["record"]
    assert _records(db_session, vin) == 0


def test_another_vin_on_the_configuration_is_refused(db_session):
    dealership = _dealership(db_session)
    config = _record_configuration(db_session, dealership.id, vin=unique_vin())
    vin = unique_vin()

    with pytest.raises(UnprocessableEntityError) as refused:
        public.assign_vin_to_record_configuration(
            db_session, tenant_id=dealership.id, group_id=dealership.dealer_group_id, configuration_id=config.id, vin=vin, actor_id=None
        )

    assert refused.value.details["reason"] == "configuration_vin_differs"
    assert _records(db_session, vin) == 0


@pytest.mark.parametrize(
    ("vin", "reason"),
    [
        # The shape of a chassis number: only for a car first registered before 1981 (Anto, 2026-12-03; KAN-353).
        ("WVWZZZ1JZXW00000", "chassis_number_requires_pre_1981_registration"),
        ("WVWZZZ1JZXW0000O1", "chassis_number_requires_pre_1981_registration"),
        # Neither a VIN nor a chassis number.
        ("WVWZZZ1JZXW-00001", "vin_invalid"),
        ("WVWZZZ1JZXW00000123", "vin_invalid"),
    ],
)
def test_a_vin_that_is_no_iso_3779_vin_is_refused(db_session, vin, reason):
    dealership = _dealership(db_session)
    config = _record_configuration(db_session, dealership.id)

    with pytest.raises(UnprocessableEntityError) as refused:
        public.assign_vin_to_record_configuration(
            db_session, tenant_id=dealership.id, group_id=dealership.dealer_group_id, configuration_id=config.id, vin=vin, actor_id=None
        )

    assert refused.value.details["reason"] == reason


def test_another_betriebs_configuration_is_a_404(db_session):
    config = _record_configuration(db_session, _dealership(db_session).id)
    other = _dealership(db_session)

    with pytest.raises(NotFoundError):
        public.assign_vin_to_record_configuration(
            db_session, tenant_id=other.id, group_id=other.dealer_group_id, configuration_id=config.id, vin=unique_vin(), actor_id=None
        )


def test_the_callers_transaction_is_never_touched(db_session):
    """ADR-047: Vehicle commits on its own sessions; the caller's pending work is neither
    committed nor rolled back."""

    dealership = _dealership(db_session)
    config = _record_configuration(db_session, dealership.id)
    code = f"pending-{uuid.uuid4().hex[:8]}"
    db_session.add(Brand(code=code, display_name="Pending"))
    db_session.flush()  # pending in the caller's transaction, not committed

    public.assign_vin_to_record_configuration(
        db_session, tenant_id=dealership.id, group_id=dealership.dealer_group_id, configuration_id=config.id, vin=unique_vin(), actor_id=None
    )

    assert db_session.scalar(select(func.count()).select_from(Brand).where(Brand.code == code)) == 1
    db_session.rollback()
    assert db_session.scalar(select(func.count()).select_from(Brand).where(Brand.code == code)) == 0


def test_a_vin_naming_a_merged_record_is_refused(db_session):
    from app.vehicle.models.vehicle_mdm import VehicleMdm as Row

    dealership = _dealership(db_session)
    survivor = vehicle_mdm_service.create_vehicle_mdm(db_session, vin=unique_vin(), catalogue_variant_id=None)
    duplicate_vin = unique_vin()
    duplicate = vehicle_mdm_service.create_vehicle_mdm(db_session, vin=duplicate_vin, catalogue_variant_id=None)
    db_session.flush()
    db_session.get(Row, duplicate.id).merged_into_vehicle_id = survivor.id
    db_session.commit()
    config = _record_configuration(db_session, dealership.id)

    with pytest.raises(ConflictError) as refused:
        public.assign_vin_to_record_configuration(
            db_session, tenant_id=dealership.id, group_id=dealership.dealer_group_id, configuration_id=config.id, vin=duplicate_vin, actor_id=None
        )

    assert refused.value.details["reason"] == "vin_names_merged_vehicle"
    db_session.expire_all()
    assert db_session.get(VehicleConfiguration, config.id).vin is None


# --- PR-3b (ADR-242 T20): the record a VIN would name, asked before the workshop writes ---------------


def test_the_finder_names_a_registered_cars_record_and_creates_nothing(db_session):
    dealership = _dealership(db_session)
    vin = unique_vin()
    existing = vehicle_mdm_service.create_vehicle_mdm(db_session, vin=vin, catalogue_variant_id=None)
    db_session.commit()
    config = _record_configuration(db_session, dealership.id)
    unknown = unique_vin()

    assert (
        public.find_record_for_configuration_vin(
            db_session, tenant_id=dealership.id, configuration_id=config.id, vin=vin.lower()
        )
        == existing.id
    )
    assert (
        public.find_record_for_configuration_vin(
            db_session, tenant_id=dealership.id, configuration_id=config.id, vin=unknown
        )
        is None
    )
    db_session.expire_all()
    assert _records(db_session, unknown) == 0
    assert db_session.get(VehicleConfiguration, config.id).vin is None


def _merged(db_session) -> tuple[VehicleMdm, str]:
    """A survivor and the VIN of the duplicate merged into it."""

    survivor = vehicle_mdm_service.create_vehicle_mdm(db_session, vin=unique_vin(), catalogue_variant_id=None)
    duplicate_vin = unique_vin()
    duplicate = vehicle_mdm_service.create_vehicle_mdm(db_session, vin=duplicate_vin, catalogue_variant_id=None)
    db_session.flush()
    db_session.get(VehicleMdm, duplicate.id).merged_into_vehicle_id = survivor.id
    db_session.commit()
    return survivor, duplicate_vin


def test_the_finder_refuses_a_vin_naming_a_merged_record_as_the_assignment_does(db_session):
    # The assignment refuses it (`test_a_vin_naming_a_merged_record_is_refused`); so does its read,
    # naming the survivor and its VIN — never «the car is here» on the survivor's stay.
    dealership = _dealership(db_session)
    survivor, duplicate_vin = _merged(db_session)
    config = _record_configuration(db_session, dealership.id)

    with pytest.raises(ConflictError) as refused:
        public.find_record_for_configuration_vin(
            db_session, tenant_id=dealership.id, configuration_id=config.id, vin=duplicate_vin
        )

    assert refused.value.details["reason"] == "vin_names_merged_vehicle"
    assert refused.value.details["vehicleId"] == str(survivor.id)


def test_the_finder_follows_a_link_made_before_a_merge_to_the_survivor(db_session):
    # The assignment's retry answers the configuration's link; a merge since then left one record alive.
    dealership = _dealership(db_session)
    config = _record_configuration(db_session, dealership.id)
    vin = unique_vin()
    linked = public.assign_vin_to_record_configuration(
        db_session, tenant_id=dealership.id, group_id=dealership.dealer_group_id, configuration_id=config.id, vin=vin, actor_id=None
    )
    survivor = vehicle_mdm_service.create_vehicle_mdm(db_session, vin=unique_vin(), catalogue_variant_id=None)
    db_session.flush()
    db_session.get(VehicleMdm, linked.vehicle_id).merged_into_vehicle_id = survivor.id
    db_session.commit()

    assert (
        public.find_record_for_configuration_vin(
            db_session, tenant_id=dealership.id, configuration_id=config.id, vin=vin
        )
        == survivor.id
    )


def test_the_finder_refuses_a_chassis_number_without_a_make(db_session):
    dealership = _dealership(db_session)
    config = _record_configuration(db_session, dealership.id)
    row = db_session.get(VehicleConfiguration, config.id)
    row.first_registration_date = dt.date(1975, 5, 1)
    row.brand_display_name = None
    db_session.commit()

    with pytest.raises(UnprocessableEntityError) as refused:
        public.find_record_for_configuration_vin(
            db_session, tenant_id=dealership.id, configuration_id=config.id, vin="112345678"
        )

    assert refused.value.details["reason"] == "chassis_number_requires_make"


@pytest.mark.parametrize(
    ("vin", "error", "reason"),
    [
        ("WVWZZZ1KZAW-0000", UnprocessableEntityError, "vin_invalid"),
        ("112345678", UnprocessableEntityError, "chassis_number_requires_pre_1981_registration"),
    ],
)
def test_the_finder_refuses_what_the_assignment_refuses(db_session, vin, error, reason):
    dealership = _dealership(db_session)
    config = _record_configuration(db_session, dealership.id)

    with pytest.raises(error) as refused:
        public.find_record_for_configuration_vin(
            db_session, tenant_id=dealership.id, configuration_id=config.id, vin=vin
        )

    assert refused.value.details["reason"] == reason


def test_the_finder_does_not_see_another_betriebs_configuration(db_session):
    config = _record_configuration(db_session, _dealership(db_session).id)

    with pytest.raises(NotFoundError):
        public.find_record_for_configuration_vin(
            db_session, tenant_id=_dealership(db_session).id, configuration_id=config.id, vin=unique_vin()
        )
