"""«VIN korrigieren» on a bought car (KAN-557, ADR-116 (2)-(3); KAN-535 for a pre-1981 chassis number).

Split out of `services/stock_item.py` by KAN-1625 with no change of behaviour: the correction, its
stock half and ADR-047's compensation. `stock_item.correct_vin` is the API's door to it."""

import logging
import uuid

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, UnprocessableEntityError
from app.core.outbox import publish
from app.core.validators import is_valid_vin, normalise_vin
from app.inventory.models.stock_item import StockItem
from app.inventory.schemas.stock_item import StockItemVinCorrectionRequest
from app.inventory.services.stock_holding import held_with_vin, lock_vin
from app.inventory.services.stock_holding import vin_already_in_stock as _vin_already_in_stock
from app.inventory.services.stock_item import (
    _item_in_stock_with_vehicle,
    _item_in_stock_with_vin,
    configuration_vin_differs_error,
)
from app.inventory.services.stock_item_audit import StockItemAuditAction, record_stock_item_audit
from app.inventory.services.stock_item_events import stock_item_event
from app.vehicle.public import correct_vehicle_vin, find_vehicle_mdm_carrying_corrected_vin, get_configuration_for_host

logger = logging.getLogger(__name__)


def correct_vin(
    db: Session, *, item: StockItem, data: StockItemVinCorrectionRequest, actor_id: uuid.UUID | None
) -> StockItem:
    """KAN-557 «VIN korrigieren» (ADR-116 (2)-(3); Anto, 2026-11-03, on
    KAN-544: «wir lassen eine Korrektur am Lager zu»). The VIN a car in
    stock was bought under was wrong; the correction travels to every record
    that carries it — the stock item, its vehicle-mdm record and its
    configuration — so the three describe one car again.

    **Two contexts, two transactions (ADR-047).** Vehicle owns the VIN: it is
    asked first, through `vehicle.public.correct_vehicle_vin`, which rewrites
    the record and the configuration and commits on its own session. A
    refusal there leaves this item untouched. Then the item is written,
    audited `vin_corrected` and `inventory.stock_item.vin_corrected` is
    published, in this session's one commit. Should that fail, the
    compensation asks Vehicle to put the old VIN back (the same call, VINs
    swapped, audited `vin_correction_reverted`); should even that fail, the
    nightly reconciliation reports the drift (rule 10). A retry with the
    same Idempotency-Key completes it: Vehicle's step is compare-and-set and
    writes nothing a second time.

    Refused before anything is written: the car has left stock (409
    `vin_correction_left_stock`); it has no vehicle-mdm record — a pipeline
    car never bought, whose VIN is corrected in its configuration and wins at
    booking (KAN-575) — (409 `vin_correction_needs_vehicle`); the VIN is the
    one it has (422 `vin_unchanged`); another car the Betrieb holds carries it —
    on its item, its record or only its configuration (409 `vin_already_in_stock`,
    KAN-1802, Anto's ruling 5 on KAN-1263; a car taken in meanwhile is found
    only after Vehicle's step: written, then compensated); the configuration
    names a third VIN
    (422 `configuration_vin_differs`). Vehicle's refusals pass through
    (`vin_belongs_to_other_vehicle`, `vin_names_merged_vehicle` — KAN-729,
    `vehicle_vin_changed`, `vehicle_merged`).

    KAN-535 (Anto, 2026-11-14, option B): a pre-1981 car bought under its
    chassis number has that number corrected here, under the same rules —
    the record keeps its make and first registration, a number another car
    of the same make carries is `vin_already_in_stock` (this Betrieb's
    stock) or `vin_belongs_to_other_vehicle`, and a real VIN makes it a VIN
    record. A car bought under a VIN takes no chassis number (422
    `invalid_vin`).

    **A car taken in meanwhile (KAN-1802).** The check above holds no lock;
    after Vehicle's step it is asked again under the (Betrieb, VIN) lock the
    four intake paths take (`stock_holding.lock_vin`, ADR-503), so a create
    naming the same car is waited for and then refuses this correction — or,
    taken after it, sees this car and is refused itself. That refusal, and any
    failure of the check, comes after Vehicle has written, so Vehicle's step is
    compensated under the item's lock, as for a failed stock write. Only the
    VIN's lock, and only once Vehicle has committed: while Vehicle's own
    session waits for this car's configuration row, this transaction holds no
    advisory lock a configurator PATCH holding that row could wait for.
    Afterwards one could only after two PATCHes within those milliseconds: the
    PATCH asks for a VIN's lock only when it types a VIN other than the row's
    (`vehicle/api/configuration.py::_refuse_vin_of_a_car_in_stock`), and the
    row carries the new VIN by then — unless a first PATCH moved it to a third
    VIN and a second types the new one back, which then waits for this
    transaction while holding the row a compensation would write (KAN-1913).

    The caller loaded `item` with its row lock and checked If-Match."""

    if item.left_stock_at is not None:
        raise ConflictError(
            f"Stock item {item.stock_number} has left stock — its VIN is no longer corrected here.",
            details={"reason": "vin_correction_left_stock", "stockItemId": str(item.id)},
        )
    if item.vehicle_id is None or item.vin is None:
        raise ConflictError(
            f"Stock item {item.stock_number} has no vehicle record yet — correct the VIN in its configuration.",
            details={"reason": "vin_correction_needs_vehicle", "stockItemId": str(item.id)},
        )
    old_vin = item.vin
    new_vin = data.new_vin
    tenant_id = item.tenant_id
    configuration_id = item.configuration_id
    if new_vin == old_vin:
        raise UnprocessableEntityError(
            "The new VIN is the one the car already has.",
            details={"field": "newVin", "reason": "vin_unchanged"},
        )
    if is_valid_vin(new_vin):
        _refuse_a_held_car(db, item=item, vin=new_vin)
    elif is_valid_vin(old_vin):
        # A car bought under a VIN keeps a VIN; only a pre-1981 car bought
        # under its chassis number takes a chassis number (KAN-535). Vehicle
        # refuses it too; refused here first, before anything is looked up.
        raise UnprocessableEntityError(
            f"'{new_vin}' is not a VIN.", details={"field": "newVin", "reason": "invalid_vin"}
        )
    else:
        _check_chassis_number_not_in_stock(db, item=item, chassis_number=new_vin)
    if item.configuration_id is not None:
        configuration = get_configuration_for_host(db, tenant_id=item.tenant_id, configuration_id=item.configuration_id)
        if configuration.vin is not None and normalise_vin(configuration.vin) not in (old_vin, new_vin):
            raise configuration_vin_differs_error(field="newVin")

    vehicle = correct_vehicle_vin(
        db,
        vehicle_id=item.vehicle_id,
        old_vin=old_vin,
        new_vin=new_vin,
        reason=data.reason,
        actor_id=actor_id,
        tenant_id=item.tenant_id,
        configuration_id=item.configuration_id,
    )

    def compensate() -> None:
        if vehicle.record_changed or vehicle.configuration_changed:
            # Only what this call changed is put back: a record already
            # carrying the new VIN stays; a configuration it only re-linked
            # is re-linked, never given the old VIN.
            _compensate_vin_correction(
                db,
                vehicle_id=vehicle.vehicle_id,
                tenant_id=tenant_id,
                configuration_id=configuration_id if vehicle.configuration_changed else None,
                include_record=vehicle.record_changed,
                relink_configuration_only=not vehicle.configuration_vin_changed,
                restore_chassis_make_key=vehicle.previous_chassis_make_key,
                old_vin=old_vin,
                new_vin=new_vin,
                reason=data.reason,
                actor_id=actor_id,
            )

    try:
        if is_valid_vin(new_vin):
            lock_vin(db, tenant_id=tenant_id, vin=new_vin)
            _refuse_a_held_car(db, item=item, vin=new_vin)
        _write_corrected_vin(db, item=item, old_vin=old_vin, new_vin=new_vin, reason=data.reason, actor_id=actor_id)
        db.commit()
    except Exception:
        # Compensate before this transaction ends: every stock write was
        # flushed inside `_write_corrected_vin`'s savepoint, so a refused one
        # rolled back only that savepoint and the item's row lock is still
        # held — no second correction of the item slips in between. (Only a
        # failure of the COMMIT itself ends it first; reconciliation reports
        # what that leaves.) Vehicle's own session needs nothing from this one.
        # So for a car found under the VIN's lock (KAN-1802) and any failure
        # of that check: Vehicle has written by now.
        compensate()
        db.rollback()
        raise
    db.refresh(item)
    return item


def _refuse_a_held_car(db: Session, *, item: StockItem, vin: str) -> None:
    """KAN-1802: 409 `vin_already_in_stock`, naming the holder, when another car
    this Betrieb holds (not out of stock, pipeline included) is the one with this
    ISO VIN — by its item's VIN, its vehicle-mdm record or only its
    configuration's (`stock_holding.held_with_vin`, the four intake paths'
    reading). This car itself is left out: its record or configuration may
    carry the new VIN already."""

    held_by = held_with_vin(db, tenant_id=item.tenant_id, vin=vin, excluding_item_id=item.id)
    if held_by is not None:
        raise _vin_already_in_stock(held_by)


def _check_chassis_number_not_in_stock(db: Session, *, item: StockItem, chassis_number: str) -> None:
    """KAN-535: a pre-1981 car's corrected chassis number names the car of
    another record when that record has the number and the same make
    (`vehicle.public.find_vehicle_mdm_carrying_corrected_vin`; the number
    alone may be another make's car). When this Betrieb holds that car in
    stock, the correction is refused as a VIN in stock is — 409
    `vin_already_in_stock` naming the holder — before anything is written;
    any other record carrying it is Vehicle's refusal
    (`vin_belongs_to_other_vehicle`)."""

    if item.vehicle_id is None:  # refused by the caller already (`vin_correction_needs_vehicle`)
        return
    other = find_vehicle_mdm_carrying_corrected_vin(db, vehicle_id=item.vehicle_id, new_vin=chassis_number)
    if other is None:
        return
    held_by = _item_in_stock_with_vehicle(db, tenant_id=item.tenant_id, vehicle_id=other.id, excluding=item.id)
    if held_by is not None:
        raise _vin_already_in_stock(held_by)


def _write_corrected_vin(
    db: Session, *, item: StockItem, old_vin: str, new_vin: str, reason: str, actor_id: uuid.UUID | None
) -> None:
    """The stock half of the correction: the row, its audit row and its
    event, in the caller's transaction — all three flushed inside one
    savepoint, so a refused write rolls back only that savepoint and the
    caller's transaction (with the item's row lock) stays open for the
    compensation; the commit that follows has nothing left to flush. A
    racing writer that took the VIN into this Betrieb's stock meanwhile is
    refused by the unique index — mapped to the same 409 the pre-check
    gives."""

    payload: dict[str, object] = {
        "stockNumber": item.stock_number,
        "vehicleId": str(item.vehicle_id),
        "previousVin": old_vin,
        "vin": new_vin,
        "correctedBy": str(actor_id) if actor_id else None,
    }
    if item.configuration_id is not None:
        payload["configurationId"] = str(item.configuration_id)
    try:
        with db.begin_nested():
            item.vin = new_vin
            item.updated_by = actor_id
            item.version += 1
            db.flush()
            record_stock_item_audit(
                db,
                item_id=item.id,
                tenant_id=item.tenant_id,
                action=StockItemAuditAction.VIN_CORRECTED,
                actor_id=actor_id,
                before={"vin": old_vin},
                after={"vin": new_vin},
                reason=reason,
            )
            publish(
                db,
                stock_item_event(item, "inventory.stock_item.vin_corrected", payload),
            )
            db.flush()
    except IntegrityError:
        held_by = _item_in_stock_with_vin(db, tenant_id=item.tenant_id, vin=new_vin, excluding=item.id)
        if held_by is None:
            raise
        raise _vin_already_in_stock(held_by) from None


def _compensate_vin_correction(
    db: Session,
    *,
    vehicle_id: uuid.UUID,
    tenant_id: uuid.UUID,
    configuration_id: uuid.UUID | None,
    include_record: bool,
    relink_configuration_only: bool,
    restore_chassis_make_key: str | None,
    old_vin: str,
    new_vin: str,
    reason: str,
    actor_id: uuid.UUID | None,
) -> None:
    """ADR-047's compensating action: Vehicle puts the old VIN back on what
    this correction changed — the record when `include_record` (a chassis
    number corrected to a VIN with its make key, `restore_chassis_make_key`,
    KAN-535), the configuration when `configuration_id` is given (only its
    link, when `relink_configuration_only`) — and nothing else. The two legs share
    Vehicle's one transaction: should the configuration leg be refused (it
    names a third VIN by now), the record's revert is rolled back with it,
    logged at ERROR and reported by reconciliation. A failure here is logged at
    ERROR and left to the nightly reconciliation, which reports a stock item
    whose VIN differs from its record's or its configuration's."""

    try:
        correct_vehicle_vin(
            db,
            vehicle_id=vehicle_id,
            old_vin=new_vin,
            new_vin=old_vin,
            reason=reason,
            actor_id=actor_id,
            tenant_id=tenant_id,
            configuration_id=configuration_id,
            compensation=True,
            include_record=include_record,
            relink_configuration_only=relink_configuration_only,
            restore_chassis_make_key=restore_chassis_make_key,
        )
    except Exception:
        logger.exception(
            "VIN correction compensation failed; the nightly reconciliation will report the drift",
            extra={"vehicleId": str(vehicle_id), "tenantId": str(tenant_id)},
        )
