"""A car before its VIN gets its VIN (KAN-862, ADR-242 (1) and (4); rulings 36, 184).

A workshop order can name a customer's car that has no vehicle-mdm record yet: by a
configuration in mode `record` (the configurator's «find the car» step), holding the plate
and an empty VIN. When the VIN arrives — on the order's overview or in «Fahrzeug ist da» —
Vehicle's half is this one function, offered as
`app.vehicle.public.assign_vin_to_record_configuration`:

1. the VIN is normalised (`normalise_vin`) and must be an ISO 3779 VIN (422 `vin_invalid`);
2. the configuration (this Betrieb's, else 404, rule 7) must be in mode `record` — the host
   `service_order` takes no other (422 `configuration_mode_not_allowed`, PRD v1.4 matrix);
3. a configuration that already carries **another** VIN is refused (422
   `configuration_vin_differs`): it describes another car, and a typo is corrected by
   «VIN korrigieren», not here;
4. `resolve_vehicle_mdm_by_vin` finds the car's record or creates it (FR-V-15: one VIN, one
   car), on its own session;
5. the configuration takes the VIN and is linked to that record (the three-column link the
   configurator itself derives from a VIN, `_link_vehicle_if_vin_resolves`), audited
   (`vin_assigned`), and `configuration.updated` is stated.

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
from app.core.errors import NotFoundError, UnprocessableEntityError
from app.core.validators import normalise_vin
from app.vehicle.models.configuration import ConfigurationMode, VehicleConfiguration
from app.vehicle.services.configuration import _ENTITY_TYPE, _link_vehicle_if_vin_resolves, _publish
from app.vehicle.services.host_configuration import RECORD, ConfigurationModeNotAllowedError
from app.vehicle.services.vin_resolution import resolve_vehicle_mdm_by_vin

# ISO 3779: 17 characters, letters and digits, never I, O or Q — vehicle-mdm's own rule.
_ISO_VIN_LETTERS = frozenset("ABCDEFGHJKLMNPRSTUVWXYZ0123456789")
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
    vin = normalise_vin(value)
    if len(vin) != 17 or not set(vin) <= _ISO_VIN_LETTERS:
        raise UnprocessableEntityError(
            "A VIN is 17 letters and digits, never I, O or Q.", details={"reason": "vin_invalid", "field": "vin"}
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


def assign_vin_to_record_configuration(
    db: Session, *, tenant_id: uuid.UUID, configuration_id: uuid.UUID, vin: str, actor_id: uuid.UUID | None
) -> ConfigurationVinAssigned:
    """The configuration takes `vin` and is linked to the car's record, found or created.
    `db` is used for its bind only; everything is committed on Vehicle's own sessions
    before this returns."""

    value = _vin(vin)
    with Session(bind=db.get_bind(), autoflush=False, expire_on_commit=False) as own:
        config = _locked(own, tenant_id=tenant_id, configuration_id=configuration_id)
        _refuse(config, value)
        catalogue_variant_id = config.catalogue_variant_id
        if config.vin is not None and config.vehicle_id is not None:
            # A retried call: this VIN and its link stand (its record may be a merge's survivor).
            return ConfigurationVinAssigned(
                configuration_id=config.id, vin=config.vin, vehicle_id=config.vehicle_id,
                vehicle_label=config.vehicle_label or "", written=False,
            )
        own.rollback()  # the lock is taken again below, after the record exists

    # Vehicle's one door from a VIN to its record, on a session of its own (FR-V-15).
    resolve_vehicle_mdm_by_vin(db, vin=value, actor_id=actor_id, catalogue_variant_id=catalogue_variant_id)

    with Session(bind=db.get_bind(), autoflush=False, expire_on_commit=False) as own:
        config = _locked(own, tenant_id=tenant_id, configuration_id=configuration_id)
        _refuse(config, value)  # judged again: the row may have moved while the lock was let go
        before = {"vin": config.vin, "vehicleId": str(config.vehicle_id) if config.vehicle_id else None}
        config.vin = value
        _link_vehicle_if_vin_resolves(own, config)
        assert config.vehicle_id is not None, "the record was resolved above"
        after = {"vin": config.vin, "vehicleId": str(config.vehicle_id)}
        written = before != after
        if written:
            config.version += 1
            config.updated_by = actor_id
            own.flush()
            record_audit_event(
                own,
                entity_type=_ENTITY_TYPE,
                entity_id=config.id,
                tenant_id=config.tenant_id,
                action="vin_assigned",
                actor_id=actor_id,
                before=before,
                after=after,
            )
            _publish(own, config, "configuration.updated")
        own.commit()
        return ConfigurationVinAssigned(
            configuration_id=config.id, vin=value, vehicle_id=config.vehicle_id,
            vehicle_label=config.vehicle_label or "", written=written,
        )
