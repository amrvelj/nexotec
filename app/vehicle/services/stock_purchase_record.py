"""KAN-949 — a stock car's record learns what Stock knew of the car.

A stock car comes into stock with its configuration (the car's technical record,
ADR-068: make and model through its catalogue variant, first registration, mileage)
and no vehicle-mdm record (ADR-045). Its purchase booking promotes it: Stock resolves
the record by VIN (`vehicle.public.resolve_vehicle_mdm_by_vin`, KAN-337) and states
`inventory.pipeline_vehicle.vin_assigned`. Nothing then reached the record: the
Vehicle 360 of a bought car showed no make or model, no configuration (`GET
/v1/vehicle-mdm/{id}/configuration` 404), no mileage and no first registration
(E2E 2026-12-03, S-000004 / F-000004).

Vehicle now learns it from Stock's own fact (rule 4; ADR-047: no write inside
Stock's transaction, and Vehicle never calls Stock, ADR-131). Since KAN-949 the
fact carries, additively, the item's `configurationId` and `odometerKm`. Here, in
the consumer's transaction (the harness commits it with the processed-event row,
so a redelivery writes nothing twice):

1. **The configuration is linked to the record** (the three-column link the
   configurator derives from a VIN). One that carries no VIN takes the record's:
   the booking refused one carrying another (`configuration_vin_differs`), so it
   names this car. A configuration of another Betrieb, one that is gone, or one
   already linked to another record is left alone.
2. **The record takes what it lacks from the configuration:** its catalogue
   variant (make, model, trim) and its first registration — only where the
   record holds none. What the record already knows is never overwritten (a car
   known before, a value an advisor set on the Vehicle 360). A changed summary
   publishes `vehicle.vehicle_mdm.summary_changed` (ADR-119); the record's write is
   audited `update`, as the identity PATCH's.
3. **The mileage is recorded** on the record (`stock_purchase`), the item's
   own reading, else its configuration's, dated the day of the fact.

ADR-070 holds: no configurator path writes vehicle-mdm — here Vehicle writes its
own record from a host's fact. A fact published before KAN-949 carries no
`configurationId`; it records only the mileage it names, if any (none did).
"""

from __future__ import annotations

import datetime as dt
import uuid
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.base import utcnow
from app.core.outbox_model import OutboxMessage
from app.vehicle.models.configuration import VehicleConfiguration
from app.vehicle.models.vehicle_history import OdometerSource
from app.vehicle.models.vehicle_mdm import CatalogueMatchStatus, VehicleMdm
from app.vehicle.services.configuration import _ENTITY_TYPE as _CONFIGURATION_ENTITY_TYPE
from app.vehicle.services.configuration import _publish as _publish_configuration
from app.vehicle.services.merge import resolve_merged_id
from app.vehicle.services.vehicle_history import record_odometer_reading
from app.vehicle.services.vehicle_mdm import publish_summary_changed_if_changed, summary_fields

CONSUMER_NAME = "vehicle.record_on_stock_purchase"
EVENT_TYPE = "inventory.pipeline_vehicle.vin_assigned"

_SWISS = ZoneInfo("Europe/Zurich")


def apply_stock_purchase_message(db: Session, message: OutboxMessage) -> None:
    """The consumer's body (see the module docstring). Flushes only."""

    if message.tenant_id is None:
        raise ValueError(f"{message.event_type} message {message.id} has no tenant_id.")
    payload = message.payload or {}
    if not payload.get("vehicleId"):
        return
    vehicle = db.get(VehicleMdm, resolve_merged_id(db, uuid.UUID(payload["vehicleId"])))
    if vehicle is None:
        return

    configuration = None
    if payload.get("configurationId"):
        configuration = db.get(VehicleConfiguration, uuid.UUID(payload["configurationId"]))
        if configuration is None or configuration.tenant_id != message.tenant_id:
            configuration = None  # gone, or not this Betrieb's (rule 7): nothing to learn from
    if configuration is not None:
        _link_configuration(db, configuration, vehicle)
        _fill_record_from_configuration(db, vehicle, configuration)

    mileage = payload.get("odometerKm")
    if mileage is None and configuration is not None:
        mileage = configuration.mileage_km
    if mileage is not None and int(mileage) >= 0:
        occurred = message.occurred_at or utcnow()
        record_odometer_reading(
            db,
            vehicle_id=vehicle.id,
            value=int(mileage),
            reading_date=occurred.astimezone(_SWISS).date(),
            source=OdometerSource.STOCK_PURCHASE,
            recording_tenant_id=message.tenant_id,
            commit=False,
        )


def _link_configuration(db: Session, configuration: VehicleConfiguration, vehicle: VehicleMdm) -> None:
    if configuration.vehicle_id is not None and resolve_merged_id(db, configuration.vehicle_id) != vehicle.id:
        return  # linked to another car: the configuration is not this record's to take
    if configuration.vin is not None and configuration.vin != vehicle.vin:
        return  # names another car (the booking refuses that; a later edit may not)
    before = {
        "vin": configuration.vin,
        "vehicleId": str(configuration.vehicle_id) if configuration.vehicle_id else None,
    }
    configuration.vin = vehicle.vin
    configuration.vehicle_id = vehicle.id
    configuration.vehicle_label = vehicle.vehicle_number
    configuration.vehicle_label_refreshed_at = utcnow()
    after = {"vin": configuration.vin, "vehicleId": str(vehicle.id)}
    if before == after:
        return
    configuration.version += 1
    db.flush()
    record_audit_event(
        db,
        entity_type=_CONFIGURATION_ENTITY_TYPE,
        entity_id=configuration.id,
        tenant_id=configuration.tenant_id,
        action="linked_on_stock_purchase",
        actor_id=None,
        before=before,
        after=after,
    )
    _publish_configuration(db, configuration, "configuration.updated")


def _fill_record_from_configuration(db: Session, vehicle: VehicleMdm, configuration: VehicleConfiguration) -> None:
    changes: dict[str, object] = {}
    if vehicle.catalogue_variant_id is None and configuration.catalogue_variant_id is not None:
        changes["catalogue_variant_id"] = configuration.catalogue_variant_id
    if vehicle.first_registration_date is None and configuration.first_registration_date is not None:
        changes["first_registration_date"] = configuration.first_registration_date
    if not changes:
        return
    summary_before = summary_fields(vehicle)
    before = {_AUDIT_NAMES[field]: _audit_value(getattr(vehicle, field)) for field in changes}
    for field, value in changes.items():
        setattr(vehicle, field, value)
    if "catalogue_variant_id" in changes:
        vehicle.catalogue_match_status = CatalogueMatchStatus.MATCHED  # as a record created with its variant
    vehicle.version += 1
    db.flush()
    # make/model/trim are read through the variant; the session may hold the old one.
    db.expire(vehicle, ["catalogue_variant"])
    record_audit_event(
        db,
        entity_type="vehicle_mdm",
        entity_id=vehicle.id,
        tenant_id=None,
        action="update",
        actor_id=None,
        before=before,
        after={_AUDIT_NAMES[field]: _audit_value(value) for field, value in changes.items()},
        reason="stock_purchase",
    )
    publish_summary_changed_if_changed(db, vehicle=vehicle, before=summary_before)


_AUDIT_NAMES = {"catalogue_variant_id": "catalogueVariantId", "first_registration_date": "firstRegistrationDate"}


def _audit_value(value: object) -> object:
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    return value
