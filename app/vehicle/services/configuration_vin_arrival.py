"""A car before its VIN gets its VIN (KAN-862, ADR-242 (1) and (4); rulings 36, 184).

A workshop order can name a customer's car that has no vehicle-mdm record yet: by a
configuration in mode `record` (the configurator's «find the car» step), holding the plate
and an empty VIN. When the VIN arrives — on the order's overview or in «Fahrzeug ist da» —
Vehicle's half is this one function, offered as
`app.vehicle.public.assign_vin_to_record_configuration`:

1. the VIN is normalised (`normalise_vin`) and must be an ISO 3779 VIN (422 `vin_invalid`) — or,
   for a car first registered before 1981, a chassis number (Anto, 2026-12-03: KAN-353's rule, as
   Stock, the trade-in and «VIN korrigieren» take it; 422 `chassis_number_requires_pre_1981_registration`
   against the configuration's first registration);
2. the configuration (this Betrieb's, else 404, rule 7) must be in mode `record` — the host
   `service_order` takes no other (422 `configuration_mode_not_allowed`, PRD v1.4 matrix);
3. a configuration that already carries **another** VIN is refused (422
   `configuration_vin_differs`): it describes another car, and a typo is corrected by
   «VIN korrigieren», not here;
4. `resolve_vehicle_mdm_by_vin` finds the car's record or creates it (FR-V-15: one VIN, one
   car), on its own session; a chassis number's record is that number together with the
   configuration's make and first registration (`resolve_vehicle_mdm_by_chassis_number`, KAN-535,
   as a purchase booking makes it; 422 `chassis_number_requires_make` without a make);
5. the configuration takes the VIN and is linked to that record (the three-column link the
   configurator itself derives from a VIN, `_link_vehicle_if_vin_resolves`; a chassis number's,
   which the configurator never derives from the number alone, is set to the record just
   resolved by number and make — ADR-242 T17), audited (`vin_assigned`), and
   `configuration.updated` is stated;
6. in the same transaction the plate the desk typed on the configuration enters the group's
   register on that record, source «Werkstatt, vor der VIN» (KAN-942, `services/workshop_plate.py`).
   A plate on another car of the group is a question for the desk (409
   `plate_current_on_other_vehicle`), asked before the record is made or the VIN is written, unless
   the desk answered it with the order (`services/order_plate.py`).

**On a session of its own**, like `resolve_vehicle_mdm_by_vin` (ADR-047, rule 12): the
caller's transaction is never touched, and Vehicle commits its own work before Aftersales
re-keys its orders in its own transaction. No compensation is needed (ADR-242 (4)):
resolving a VIN is idempotent and the link is harmless, so a second call with the same VIN —
an Aftersales half retried — writes nothing and answers the same record.

ADR-070 holds: the configurator's own paths still never write vehicle-mdm
(`test_configuration_never_writes_vehicle_mdm.py`); here the host hands over a VIN, and the
record is Vehicle's one VIN-to-record door's, as Stock's booking uses it.
"""

from __future__ import annotations

import dataclasses
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.base import utcnow
from app.core.errors import NotFoundError, UnprocessableEntityError
from app.core.own_session import own_session
from app.core.validators import (
    is_chassis_number,
    is_chassis_number_spelling,
    is_valid_vin,
    normalise_vin,
    require_vin_or_pre_1981_chassis_number,
)
from app.vehicle.models.configuration import ConfigurationMode, VehicleConfiguration
from app.vehicle.models.vehicle_mdm import VehicleMdm
from app.vehicle.services.configuration import _ENTITY_TYPE, _link_vehicle_if_vin_resolves, _publish
from app.vehicle.services.corrected_plate import PLATE_ID
from app.vehicle.services.group_vehicle import note_betrieb_knows
from app.vehicle.services.host_configuration import RECORD, ConfigurationModeNotAllowedError
from app.vehicle.services.plate import lock_plate
from app.vehicle.services.vehicle_mdm import (
    get_vehicle_mdm_by_chassis_number,
    get_vehicle_mdm_by_vin,
    get_vehicle_mdm_or_404,
    live_vehicle_mdm,
    require_chassis_number_identity,
)
from app.vehicle.services.vin_resolution import (
    ResolvedVehicleMdm,
    refusal_naming_merged_record,
    resolve_vehicle_mdm_by_chassis_number,
    resolve_vehicle_mdm_by_vin,
)
from app.vehicle.services.workshop_plate import (
    PlateAnswer,
    check_workshop_plate,
    record_workshop_plate,
    typed_kontrollschild,
)

HOST = "service order"


@dataclasses.dataclass(frozen=True)
class ConfigurationVinAssigned:
    """What the host gets back: plain values, never the rows (ADR-162)."""

    configuration_id: uuid.UUID
    vin: str
    vehicle_id: uuid.UUID
    # The record's number, the label of the three-column link the host keeps.
    vehicle_label: str
    # False when the configuration already carried this VIN and this link: nothing written.
    written: bool


def _vin(value: str) -> str:
    """The one spelling (`normalise_vin`); a VIN by vehicle-mdm's own rule (`is_valid_vin`) or the
    shape of a chassis number, which `_refuse` then judges against the first registration."""

    vin = normalise_vin(value)
    if not is_valid_vin(vin) and not is_chassis_number_spelling(vin):
        raise UnprocessableEntityError(
            "A VIN is 17 letters and digits, never I, O or Q; a car first registered before 1981 may carry a "
            "chassis number of 1 to 17 letters and digits.",
            details={"reason": "vin_invalid", "field": "vin"},
        )
    return vin


def _locked(own: Session, *, tenant_id: uuid.UUID, configuration_id: uuid.UUID) -> VehicleConfiguration:
    config = own.scalar(
        select(VehicleConfiguration)
        .where(VehicleConfiguration.id == configuration_id, VehicleConfiguration.tenant_id == tenant_id)
        .with_for_update(key_share=True)
    )
    if config is None:
        raise NotFoundError(f"Configuration {configuration_id} was not found.")
    return config


def _refuse(config: VehicleConfiguration, vin: str) -> None:
    if config.mode is not ConfigurationMode.RECORD:
        raise ConfigurationModeNotAllowedError(host=HOST, mode=config.mode.value, allowed=(RECORD,))
    if config.vin is not None and normalise_vin(config.vin) != vin:
        raise UnprocessableEntityError(
            "This configuration already carries another VIN; it describes another car.",
            details={"reason": "configuration_vin_differs", "field": "vin"},
        )
    # KAN-353's rule against the car's own first registration (a chassis number only before 1981).
    require_vin_or_pre_1981_chassis_number(vin, config.first_registration_date)


def _resolve(db: Session, *, vin: str, config_values: tuple, actor_id: uuid.UUID | None) -> ResolvedVehicleMdm:
    """Vehicle's one door from the number to the car's record, on a session of its own (FR-V-15)."""

    catalogue_variant_id, make, first_registration = config_values
    if is_chassis_number(vin):
        return resolve_vehicle_mdm_by_chassis_number(
            db, chassis_number=vin, make=make, first_registration_date=first_registration, actor_id=actor_id
        )
    return resolve_vehicle_mdm_by_vin(db, vin=vin, actor_id=actor_id, catalogue_variant_id=catalogue_variant_id)


def _link(own: Session, config: VehicleConfiguration, resolved: ResolvedVehicleMdm) -> None:
    """The three-column link: derived from a VIN as the configurator derives it; for a chassis
    number, the record resolved by number and make (its merge's survivor, if merged since)."""

    if not is_chassis_number(config.vin):
        _link_vehicle_if_vin_resolves(own, config)
        return
    vehicle = live_vehicle_mdm(own, get_vehicle_mdm_or_404(own, resolved.id))
    if config.vehicle_id != vehicle.id:
        config.vehicle_id = vehicle.id
        config.vehicle_label = vehicle.vehicle_number
        config.vehicle_label_refreshed_at = utcnow()
        note_betrieb_knows(own, tenant_id=config.tenant_id, vehicle_id=vehicle.id)  # KAN-1339


def _record_named(db: Session, config: VehicleConfiguration, value: str) -> uuid.UUID | None:
    """The record the number names already, or None (a read); 409 when it names a merged duplicate."""

    found: VehicleMdm | None
    if is_chassis_number(value):
        make_key = require_chassis_number_identity(
            chassis_number=value, make=config.brand_display_name, first_registration_date=config.first_registration_date
        )
        found = get_vehicle_mdm_by_chassis_number(db, chassis_number=value, make_key=make_key)
    else:
        found = get_vehicle_mdm_by_vin(db, value)
    if found is not None and found.merged_into_vehicle_id is not None:
        raise refusal_naming_merged_record(db, found)
    return None if found is None else found.id


def assign_vin_to_record_configuration(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    group_id: uuid.UUID,
    configuration_id: uuid.UUID,
    vin: str,
    actor_id: uuid.UUID | None,
    plate_answer: PlateAnswer | None = None,
) -> ConfigurationVinAssigned:
    """The configuration takes `vin` and is linked to the car's record, found or created, and its
    typed plate enters `group_id`'s register on that record (`plate_answer`: the desk's answer about
    the car(s) the plate is on). `db` is used for its bind only; everything is committed on Vehicle's
    own sessions before this returns."""

    answer = plate_answer or PlateAnswer()

    value = _vin(vin)
    with own_session(db) as own:
        config = _locked(own, tenant_id=tenant_id, configuration_id=configuration_id)
        _refuse(config, value)
        config_values = (config.catalogue_variant_id, config.brand_display_name, config.first_registration_date)
        if config.vin is not None and config.vehicle_id is not None:
            # A retried call: this VIN and its link stand (its record may be a merge's survivor), and
            # so does the plate, recorded with them.
            return ConfigurationVinAssigned(
                configuration_id=config.id, vin=config.vin, vehicle_id=config.vehicle_id,
                vehicle_label=config.vehicle_label or "", written=False,
            )
        # KAN-942: a question about the plate is asked before anything is written — a VIN refused here
        # leaves no record behind. The record's own locks judge it again below.
        check_workshop_plate(
            own,
            vehicle_id=_record_named(own, config, value),
            group_id=group_id,
            typed=config.licence_plate,
            answer=answer,
            shared_with_id=config.plate_shared_with_id,
        )
        own.rollback()  # the lock is taken again below, after the record exists

    resolved = _resolve(db, vin=value, config_values=config_values, actor_id=actor_id)

    with own_session(db) as own:
        config = _locked(own, tenant_id=tenant_id, configuration_id=configuration_id)
        _refuse(config, value)  # judged again: the row may have moved while the lock was let go
        typed = typed_kontrollschild(config.licence_plate)
        if typed is not None:
            # The register's order: the plate, then the group's row of the car that `_link` writes.
            # The other way round deadlocks with `record_plate` on the same car and plate.
            lock_plate(own, group_id=group_id, canton=typed[0], plate=typed[1])
        before = {"vin": config.vin, "vehicleId": str(config.vehicle_id) if config.vehicle_id else None}
        config.vin = value
        _link(own, config, resolved)
        assert config.vehicle_id is not None, "the record was resolved above"
        after = {"vin": config.vin, "vehicleId": str(config.vehicle_id)}
        written = before != after
        if written:
            config.version += 1
            config.updated_by = actor_id
            own.flush()
            plate = record_workshop_plate(
                own,
                vehicle_id=config.vehicle_id,
                group_id=group_id,
                recording_tenant_id=config.tenant_id,
                actor_id=actor_id,
                typed=config.licence_plate,
                answer=answer,
                shared_with_id=config.plate_shared_with_id,
            )
            record_audit_event(
                own,
                entity_type=_ENTITY_TYPE,
                entity_id=config.id,
                tenant_id=config.tenant_id,
                action="vin_assigned",
                actor_id=actor_id,
                before=before,
                # KAN-1630: which assignment this VIN recorded, for «VIN korrigieren» to take along.
                after={**after, **({PLATE_ID: str(plate.id)} if plate is not None else {})},
            )
            _publish(own, config, "configuration.updated")
        own.commit()
        return ConfigurationVinAssigned(
            configuration_id=config.id, vin=value, vehicle_id=config.vehicle_id,
            vehicle_label=config.vehicle_label or "", written=written,
        )


def find_record_for_configuration_vin(
    db: Session, *, tenant_id: uuid.UUID, configuration_id: uuid.UUID, vin: str
) -> uuid.UUID | None:
    """The record `assign_vin_to_record_configuration` would link this configuration to, if it
    exists already, or None; a read that writes nothing (KAN-862 PR-3b, ADR-242 T20). The same
    refusals as the assignment, so a VIN that would be refused is refused before the host writes
    anything: 404 another Betrieb's configuration, 422 `vin_invalid`,
    `chassis_number_requires_pre_1981_registration`, `chassis_number_requires_make`,
    `configuration_mode_not_allowed`, `configuration_vin_differs`, 409 `vin_names_merged_vehicle`
    (a number naming a merged duplicate). Only a configuration already linked by an earlier
    assignment follows its record to a merge's survivor, as the assignment's retry answers it."""

    value = _vin(vin)
    config = db.scalar(
        select(VehicleConfiguration)
        .where(VehicleConfiguration.id == configuration_id, VehicleConfiguration.tenant_id == tenant_id)
        # read afresh: the assignment writes on Vehicle's own sessions, never through the caller's
        .execution_options(populate_existing=True)
    )
    if config is None:
        raise NotFoundError(f"Configuration {configuration_id} was not found.")
    _refuse(config, value)
    if config.vin is not None and config.vehicle_id is not None:
        return live_vehicle_mdm(db, get_vehicle_mdm_or_404(db, config.vehicle_id)).id
    return _record_named(db, config, value)
