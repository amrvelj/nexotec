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

**A purchase booked again** (KAN-1643): a stornoed car keeps its VIN and its record, so
its next booking assigns nothing. `inventory.stock_item.purchased` names the km of every
booking (`odometerKm`, additive) and whether it promoted the car (`promoted`);
`apply_purchase_booked_message` records the km of one that did not, unless it is the km
this Betrieb's last purchase already gave the record. Delivery is unordered, so the first
booking's fact, arriving after it, adds no second reading of the same km either. Only the
km: the configuration and what the record lacks were learnt from the first booking.

ADR-070 holds: no configurator path writes vehicle-mdm — here Vehicle writes its
own record from a host's fact. A fact published before KAN-949 carries no
`configurationId`; it records only the mileage it names, if any (none did). Those
cars are given the same by `backfill_from_stock_purchase` (KAN-1089), which
`scripts/backfill_vehicle_record_from_stock_purchase.py` runs once per
environment from what Stock's items name now.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import uuid
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.base import utcnow
from app.core.outbox_model import OutboxMessage, OutboxStatus
from app.core.processed_event_model import ProcessedEvent
from app.vehicle.models.configuration import VehicleConfiguration
from app.vehicle.models.vehicle_history import OdometerSource, VehicleOdometerReading
from app.vehicle.models.vehicle_mdm import CatalogueMatchStatus, VehicleMdm
from app.vehicle.services.configuration import _ENTITY_TYPE as _CONFIGURATION_ENTITY_TYPE
from app.vehicle.services.configuration import _publish as _publish_configuration
from app.vehicle.services.list_values import refresh_list_rows
from app.vehicle.services.merge import resolve_merged_id
from app.vehicle.services.vehicle_history import record_odometer_reading
from app.vehicle.services.vehicle_mdm import publish_summary_changed_if_changed, summary_fields

CONSUMER_NAME = "vehicle.record_on_stock_purchase"
EVENT_TYPE = "inventory.pipeline_vehicle.vin_assigned"
BOOKED_CONSUMER_NAME = "vehicle.odometer_on_stock_purchase"
BOOKED_EVENT_TYPE = "inventory.stock_item.purchased"

_SWISS = ZoneInfo("Europe/Zurich")


@dataclasses.dataclass(frozen=True)
class StockPurchaseLearned:
    """What one stock purchase taught the record (KAN-1089: the backfill's report)."""

    vehicle_found: bool = False
    configuration_linked: bool = False
    record_filled: bool = False
    reading_recorded: bool = False

    @property
    def changed(self) -> bool:
        return self.configuration_linked or self.record_filled or self.reading_recorded


def apply_stock_purchase_message(db: Session, message: OutboxMessage) -> None:
    """The consumer's body (see the module docstring). Flushes only."""

    if message.tenant_id is None:
        raise ValueError(f"{message.event_type} message {message.id} has no tenant_id.")
    payload = message.payload or {}
    if not payload.get("vehicleId"):
        return
    learn_from_stock_purchase(
        db,
        tenant_id=message.tenant_id,
        vehicle_id=uuid.UUID(payload["vehicleId"]),
        configuration_id=uuid.UUID(payload["configurationId"]) if payload.get("configurationId") else None,
        odometer_km=payload.get("odometerKm"),
        occurred_at=message.occurred_at or utcnow(),
    )


def apply_purchase_booked_message(db: Session, message: OutboxMessage) -> None:
    """KAN-1643 — the km of a purchase that promoted nothing (see the module docstring). A fact
    that promoted the car, or from before KAN-1643, says nothing here. Flushes only."""

    if message.tenant_id is None:
        raise ValueError(f"{message.event_type} message {message.id} has no tenant_id.")
    payload = message.payload or {}
    if payload.get("promoted") is not False or not payload.get("vehicleId") or payload.get("odometerKm") is None:
        return
    vehicle = db.get(VehicleMdm, resolve_merged_id(db, uuid.UUID(payload["vehicleId"])))
    if vehicle is None:
        return
    known = _last_stock_purchase_reading(db, vehicle_id=vehicle.id, tenant_id=message.tenant_id)
    if known is not None and known.value == int(payload["odometerKm"]):
        return
    _record_mileage(
        db,
        vehicle_id=vehicle.id,
        tenant_id=message.tenant_id,
        value=int(payload["odometerKm"]),
        day=_swiss_day(message.occurred_at or utcnow()),
    )


def backfill_from_stock_purchase(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    vehicle_id: uuid.UUID,
    configuration_id: uuid.UUID | None,
    odometer_km: int | None,
    occurred_at: dt.datetime,
) -> StockPurchaseLearned:
    """KAN-1089 — the consumer's write for a car bought before KAN-949, whose
    `vin_assigned` fact carried no `configurationId` nor `odometerKm`: Stock's
    item now names them (`scripts/backfill_vehicle_record_from_stock_purchase.py`
    reads them through `inventory.public` and calls this; Vehicle never calls
    Stock, ADR-131). The same three steps, set-if-empty as the consumer's, with
    two differences a late run needs:

    - **One stock-purchase reading per record.** A record that holds one (the
      consumer's, or a run before this one) gets none, so a second run, or a
      car the consumer already served, records nothing twice.
    - **The reading is dated the day the car came into stock** and judged
      plausible against the reading the car had on that day, not against a
      later one (a workshop's, recorded since): a lower reading than an
      *earlier* one is what FR-V-07 flags.

    Flushes only; the caller commits."""

    return learn_from_stock_purchase(
        db,
        tenant_id=tenant_id,
        vehicle_id=vehicle_id,
        configuration_id=configuration_id,
        odometer_km=odometer_km,
        occurred_at=occurred_at,
        backfill=True,
    )


def learn_from_stock_purchase(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    vehicle_id: uuid.UUID,
    configuration_id: uuid.UUID | None,
    odometer_km: int | None,
    occurred_at: dt.datetime,
    backfill: bool = False,
) -> StockPurchaseLearned:
    """The one write the consumer and the KAN-1089 backfill share (the module
    docstring's three steps). Flushes only."""

    vehicle = db.get(VehicleMdm, resolve_merged_id(db, vehicle_id))
    if vehicle is None:
        return StockPurchaseLearned()

    configuration = None
    if configuration_id is not None:
        configuration = db.get(VehicleConfiguration, configuration_id)
        if configuration is None or configuration.tenant_id != tenant_id:
            configuration = None  # gone, or not this Betrieb's (rule 7): nothing to learn from
    reason = _BACKFILL_REASON if backfill else _CONSUMER_REASON
    linked = filled = recorded = False
    if configuration is not None:
        linked = _link_configuration(db, configuration, vehicle, reason=_BACKFILL_REASON if backfill else None)
        filled = _fill_record_from_configuration(db, vehicle, configuration, reason=reason)

    mileage = odometer_km
    if mileage is None and configuration is not None:
        mileage = configuration.mileage_km
    if mileage is not None and int(mileage) >= 0:
        day = _swiss_day(occurred_at)
        if backfill:
            known = _holds_stock_purchase_reading(db, vehicle.id)
        else:
            # KAN-1643: a later booking of the car gave the record this km before this fact arrived.
            later = _last_stock_purchase_reading(db, vehicle_id=vehicle.id, tenant_id=tenant_id)
            known = later is not None and later.value == int(mileage) and later.reading_date >= day
        if not known:
            _record_mileage(
                db, vehicle_id=vehicle.id, tenant_id=tenant_id, value=int(mileage), day=day, backfill=backfill
            )
            recorded = True
    return StockPurchaseLearned(
        vehicle_found=True, configuration_linked=linked, record_filled=filled, reading_recorded=recorded
    )


def _swiss_day(moment: dt.datetime) -> dt.date:
    return moment.astimezone(_SWISS).date()


def _record_mileage(
    db: Session, *, vehicle_id: uuid.UUID, tenant_id: uuid.UUID, value: int, day: dt.date, backfill: bool = False
) -> None:
    record_odometer_reading(
        db,
        vehicle_id=vehicle_id,
        value=value,
        reading_date=day,
        source=OdometerSource.STOCK_PURCHASE,
        recording_tenant_id=tenant_id,
        commit=False,
        plausible_as_of_reading_date=backfill,
    )


def _last_stock_purchase_reading(
    db: Session, *, vehicle_id: uuid.UUID, tenant_id: uuid.UUID
) -> VehicleOdometerReading | None:
    """The newest km this Betrieb's purchases gave the record: another Betrieb's is no booking of its own."""

    return db.scalar(
        select(VehicleOdometerReading)
        .where(
            VehicleOdometerReading.vehicle_id == vehicle_id,
            VehicleOdometerReading.source == OdometerSource.STOCK_PURCHASE,
            VehicleOdometerReading.recording_tenant_id == tenant_id,
        )
        .order_by(VehicleOdometerReading.reading_date.desc(), VehicleOdometerReading.id.desc())
        .limit(1)
    )


def _holds_stock_purchase_reading(db: Session, vehicle_id: uuid.UUID) -> bool:
    return (
        db.scalar(
            select(VehicleOdometerReading.id)
            .where(
                VehicleOdometerReading.vehicle_id == vehicle_id,
                VehicleOdometerReading.source == OdometerSource.STOCK_PURCHASE,
            )
            .limit(1)
        )
        is not None
    )


_CONSUMER_REASON = "stock_purchase"
_BACKFILL_REASON = "stock_purchase_backfill"


def _link_configuration(db: Session, configuration: VehicleConfiguration, vehicle: VehicleMdm, *, reason: str | None) -> bool:
    if configuration.vehicle_id is not None and resolve_merged_id(db, configuration.vehicle_id) != vehicle.id:
        return False  # linked to another car: the configuration is not this record's to take
    if configuration.vin is not None and configuration.vin != vehicle.vin:
        return False  # names another car (the booking refuses that; a later edit may not)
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
        return False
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
        reason=reason,
    )
    _publish_configuration(db, configuration, "configuration.updated")
    return True


def _fill_record_from_configuration(
    db: Session, vehicle: VehicleMdm, configuration: VehicleConfiguration, *, reason: str
) -> bool:
    changes: dict[str, object] = {}
    if vehicle.catalogue_variant_id is None and configuration.catalogue_variant_id is not None:
        changes["catalogue_variant_id"] = configuration.catalogue_variant_id
    if vehicle.first_registration_date is None and configuration.first_registration_date is not None:
        changes["first_registration_date"] = configuration.first_registration_date
    if not changes:
        return False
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
        reason=reason,
    )
    publish_summary_changed_if_changed(db, vehicle=vehicle, before=summary_before)
    refresh_list_rows(db, [vehicle.id])  # KAN-1112
    return True


_AUDIT_NAMES = {"catalogue_variant_id": "catalogueVariantId", "first_registration_date": "firstRegistrationDate"}


def _audit_value(value: object) -> object:
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    return value


def count_unapplied_stock_purchase_facts(db: Session) -> int:
    """KAN-1089: Stock's `vin_assigned` facts this consumer has not applied yet.

    The backfill records a `stock_purchase` reading only for a record that has
    none, and the consumer records one without asking (a car bought again has a
    second stay). A fact still in flight while the backfill runs would therefore
    give the record two readings for one purchase: the backfill refuses to write
    while this count is not zero. A fact is in flight while its message is not
    published and this consumer has not recorded it as processed.
    """

    processed = select(ProcessedEvent.event_id).where(ProcessedEvent.consumer_name == CONSUMER_NAME)
    return int(
        db.scalar(
            select(func.count())
            .select_from(OutboxMessage)
            .where(
                OutboxMessage.event_type == EVENT_TYPE,
                OutboxMessage.status != OutboxStatus.PUBLISHED,
                OutboxMessage.id.not_in(processed),
            )
        )
        or 0
    )
