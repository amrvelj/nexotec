"""«VIN korrigieren» on a workshop order, Vehicle's half (KAN-935, ruling 234; ADR-242).

A VIN typed wrong at the workshop desk («VIN eintragen», «Fahrzeug ist da») linked the `record`
configuration the order names to another car's record. `configuration_vin_arrival.py` refuses a
second VIN on purpose — it only lets a VIN arrive; the correction is this function, offered as
`app.vehicle.public.correct_record_configuration_vin`:

1. the new VIN is normalised and judged as the arrival judges it (`vin_invalid`, KAN-353's
   pre-1981 rule), the configuration is this Betrieb's (404) and in mode `record`;
2. **compare-and-set**: the host names the record its orders point to, and the configuration must
   still be linked to it (a merge followed). Already carrying the new VIN, it is a retried call:
   nothing is written and the same record is answered. Carrying a third one, an earlier
   correction did not finish: 409 `configuration_vin_correction_unfinished`, naming that VIN;
3. the corrected car's record is found or created through Vehicle's one door from a VIN to a
   record (`vin_names_merged_vehicle` when it lives on another);
4. the record the VIN is corrected from is refused (422 `vin_unchanged`), and so is a car in this
   Betrieb's own stock (409 `vin_already_in_stock`): the workshop's customer's car is not it;
5. the configuration takes the VIN and the link, audited (`vin_corrected`, with the reason), and
   `configuration.updated` is stated;
6. the plate the wrong VIN put into the group's register goes along (`corrected_plate.py`, KAN-1630).

**On a session of its own** (ADR-047): Vehicle commits before the host moves its orders and stays
in its own transaction. Unlike the arrival, a second half that fails leaves the wrong thing — a
configuration naming another car than its orders — so the host then takes it back with
`revert_record_configuration_vin_correction`, which compares before it sets, too. A record the
correction created stays: it holds nothing but the VIN, and a retry finds it.

**The mileages** the stays recorded are not moved here: they follow the host's
`aftersales.service_stay.vehicle_identified` (`service_stay_readings.py`), so nothing has to be
taken back when the host's half fails.
"""

from __future__ import annotations

import dataclasses
import uuid

from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.errors import ConflictError, UnprocessableEntityError
from app.core.own_session import own_session
from app.core.validators import normalise_vin, require_vin_or_pre_1981_chassis_number
from app.vehicle.models.configuration import ConfigurationMode, VehicleConfiguration
from app.vehicle.services.configuration import _ENTITY_TYPE, _publish
from app.vehicle.services.configuration_vin_arrival import HOST, _link, _locked, _resolve, _vin
from app.vehicle.services.corrected_plate import CorrectedPlate, move_plate, recorded_with_the_vin, take_back_plate
from app.vehicle.services.host_configuration import RECORD, ConfigurationModeNotAllowedError
from app.vehicle.services.merge import resolve_merged_id
from app.vehicle.services.stock_holding import HeldStockItem, held_stock_item
from app.vehicle.services.vin_resolution import ResolvedVehicleMdm


@dataclasses.dataclass(frozen=True)
class ConfigurationVinCorrected:
    """What the host gets back, and hands to the revert: plain values, never the rows (ADR-162)."""

    configuration_id: uuid.UUID
    vin: str
    vehicle_id: uuid.UUID
    previous_vin: str | None
    previous_vehicle_id: uuid.UUID
    # False when the configuration already carried this VIN: nothing written, nothing to take back.
    written: bool
    # The assignment of the register that went along (KAN-1630).
    plate: CorrectedPlate | None = None


def _vin_unchanged(vin: str) -> UnprocessableEntityError:
    return UnprocessableEntityError(
        f"{vin} is already this car's VIN.", details={"reason": "vin_unchanged", "field": "newVin"}
    )


def _in_stock(vin: str, held: HeldStockItem) -> ConflictError:
    return ConflictError(
        f"{vin} is already in stock as {held.stock_number or 'another car'}.",
        details={
            "reason": "vin_already_in_stock",
            "stockItemId": str(held.stock_item_id),
            "stockNumber": held.stock_number,
            "field": "newVin",
        },
    )


def _judge(own: Session, config: VehicleConfiguration, *, vin: str, from_vehicle_id: uuid.UUID) -> bool:
    """The refusals of steps 1, 2 and 4 the row itself answers; True when this very correction
    stands already."""

    if config.mode is not ConfigurationMode.RECORD:
        raise ConfigurationModeNotAllowedError(host=HOST, mode=config.mode.value, allowed=(RECORD,))
    carried = normalise_vin(config.vin) if config.vin else None
    on_the_wrong_car = config.vehicle_id is None or resolve_merged_id(own, config.vehicle_id) == from_vehicle_id
    if carried == vin and config.vehicle_id is not None:
        if on_the_wrong_car:
            raise _vin_unchanged(vin)
        return True
    if not on_the_wrong_car:
        raise ConflictError(
            f"{carried} was entered on this car and its orders did not follow: enter that VIN again first.",
            details={"reason": "configuration_vin_correction_unfinished", "vin": carried, "field": "newVin"},
        )
    require_vin_or_pre_1981_chassis_number(vin, config.first_registration_date)
    return False


def _write(
    own: Session,
    config: VehicleConfiguration,
    *,
    vin: str | None,
    record: ResolvedVehicleMdm,
    action: str,
    reason: str,
    actor_id: uuid.UUID | None,
) -> None:
    """Flushes only."""

    before = {"vin": config.vin, "vehicleId": str(config.vehicle_id) if config.vehicle_id else None}
    config.vin = vin
    _link(own, config, record)
    config.version += 1
    config.updated_by = actor_id
    own.flush()
    record_audit_event(
        own,
        entity_type=_ENTITY_TYPE,
        entity_id=config.id,
        tenant_id=config.tenant_id,
        action=action,
        actor_id=actor_id,
        before=before,
        after={"vin": config.vin, "vehicleId": str(config.vehicle_id) if config.vehicle_id else None},
        reason=reason,
    )
    _publish(own, config, "configuration.updated")


def correct_record_configuration_vin(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    configuration_id: uuid.UUID,
    from_vehicle_id: uuid.UUID,
    new_vin: str,
    reason: str,
    actor_id: uuid.UUID | None,
) -> ConfigurationVinCorrected:
    """The configuration takes the corrected VIN and that car's record. `db` is used for its bind
    only; everything is committed on Vehicle's own sessions before this returns."""

    value = _vin(new_vin)
    with own_session(db) as own:
        wrong_id = resolve_merged_id(own, from_vehicle_id)
        config = _locked(own, tenant_id=tenant_id, configuration_id=configuration_id)
        if _judge(own, config, vin=value, from_vehicle_id=wrong_id):
            assert config.vehicle_id is not None  # judged: linked to another record than the wrong one
            return ConfigurationVinCorrected(
                configuration_id=config.id, vin=value, vehicle_id=resolve_merged_id(own, config.vehicle_id),
                previous_vin=None, previous_vehicle_id=wrong_id, written=False,
            )
        config_values = (config.catalogue_variant_id, config.brand_display_name, config.first_registration_date)
        own.rollback()  # the lock is taken again below, after the record exists

    resolved = _resolve(db, vin=value, config_values=config_values, actor_id=actor_id)

    with own_session(db) as own:
        if resolved.id == wrong_id:
            raise _vin_unchanged(value)
        held = held_stock_item(own, tenant_id=tenant_id, vehicle_id=resolved.id)
        if held is not None:
            raise _in_stock(value, held)
        config = _locked(own, tenant_id=tenant_id, configuration_id=configuration_id)
        previous_vin = config.vin
        # Judged again: the row may have moved while the lock was let go.
        written = not _judge(own, config, vin=value, from_vehicle_id=wrong_id)
        plate = None
        if written:
            # The register's order: the plate's lock, then the group's row of the car that `_write` notes.
            recorded = recorded_with_the_vin(
                own, entity_type=_ENTITY_TYPE, configuration_id=config.id, tenant_id=tenant_id, vehicle_id=wrong_id
            )
            _write(
                own, config, vin=value, record=resolved, action="vin_corrected", reason=reason, actor_id=actor_id
            )
            if recorded is not None and config.vehicle_id is not None:
                plate = move_plate(
                    own, recorded, vehicle_id=config.vehicle_id, tenant_id=tenant_id, actor_id=actor_id, reason=reason
                )
            own.commit()
        assert config.vehicle_id is not None, "the record was resolved above"
        return ConfigurationVinCorrected(
            configuration_id=config.id, vin=value, vehicle_id=config.vehicle_id,
            previous_vin=previous_vin if written else None, previous_vehicle_id=wrong_id, written=written, plate=plate,
        )


def revert_record_configuration_vin_correction(
    db: Session, *, tenant_id: uuid.UUID, corrected: ConfigurationVinCorrected, reason: str, actor_id: uuid.UUID | None
) -> bool:
    """The compensation: the VIN and the record the correction replaced are back on the
    configuration, on Vehicle's own session. Compare-and-set: a configuration that no longer
    carries what `corrected` wrote was changed since and is left alone. Returns whether it wrote."""

    if not corrected.written:
        return False
    with own_session(db) as own:
        config = _locked(own, tenant_id=tenant_id, configuration_id=corrected.configuration_id)
        if config.vin != corrected.vin or config.vehicle_id != corrected.vehicle_id:
            return False
        previous = ResolvedVehicleMdm(id=corrected.previous_vehicle_id, vin=corrected.previous_vin or "")
        _write(
            own, config, vin=corrected.previous_vin, record=previous, action="vin_correction_reverted",
            reason=reason, actor_id=actor_id,
        )
        if corrected.plate is not None:
            take_back_plate(own, corrected.plate, tenant_id=tenant_id, actor_id=actor_id, reason=reason)
        own.commit()
        return True
