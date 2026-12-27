"""StockItem service layer (WP-7 PR-1)."""

import datetime as dt
import hashlib
import logging
import uuid
from collections.abc import Iterable
from zoneinfo import ZoneInfo

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.core.config import get_settings
from app.core.errors import ConflictError, NotFoundError, UnprocessableEntityError
from app.core.outbox import publish
from app.core.relative_dates import session_zone, today_in_session_zone
from app.core.validators import is_chassis_number_spelling, is_valid_vin, normalise_vin
from app.inventory.models.stock_item import (
    AgeingBucket,
    LifecycleStatus,
    StockItem,
    not_deleted,
)
from app.inventory.schemas.stock_item import StockItemCreate, StockItemUpdate, StockItemVinCorrectionRequest
from app.inventory.services import commercial_change, price_rules, stock_holding, website_listing
from app.inventory.services.configuration_facts import ConfigurationFacts, refuse_other_configuration_facts
from app.inventory.services.location_labels import location_label_for, set_location
from app.inventory.services.odometer_mark import odometer_below_earlier
from app.inventory.services.stock_holding import vin_already_in_stock as _vin_already_in_stock
from app.inventory.services.stock_item_audit import StockItemAuditAction, record_stock_item_audit
from app.inventory.services.stock_item_events import stock_item_event
from app.inventory.services.stock_number import allocate_stock_number
from app.vehicle.public import (
    CONFIGURATION_MODE_BUILD,
    CONFIGURATION_MODE_RECORD,
    get_configuration_for_host,
)

logger = logging.getLogger(__name__)


# The ageing buckets' bounds in whole days on the lot (fixed, AgeingBucket);
# the grid's ageing filter reads the same two (KAN-461, services/stock_grid.py).
AGEING_GREEN_MAX_DAYS = 60
AGEING_AMBER_MAX_DAYS = 120


def on_lot_since(item: StockItem) -> dt.datetime | None:
    """KAN-1319 (Anto, 22.12.2026: «from the purchase date»): the moment the car's Standtage count
    from — the start of the Swiss day of its recorded purchase date (the moment the purchase is
    booked at), else, with no purchase recorded, the moment it came on the lot. None while it has
    never been in stock. The grid reads the same as `StockItem.grid_on_lot_since`."""

    if item.in_stock_at is None:
        return None
    if item.purchase_date is not None:
        zone = ZoneInfo(get_settings().session_timezone)
        return dt.datetime.combine(item.purchase_date, dt.time(), tzinfo=zone).astimezone(dt.UTC)
    return item.in_stock_at


def compute_days_in_stock(item: StockItem) -> int | None:
    """PRD-Stock FR-I-14 / data model `daysInStock` (KAN-926): whole days on
    the lot, from `on_lot_since` (the purchase date, KAN-1319) to today — or to
    `left_stock_at` once the car has left stock, where the count stops. None
    while the item has never been in_stock (pipeline): a factory order's time
    in the pipeline doesn't count.
    """

    since = on_lot_since(item)
    if since is None:
        return None
    until = item.left_stock_at if item.left_stock_at is not None else utcnow()
    return swiss_days_between(since, until)


def swiss_days_between(since: dt.datetime, until: dt.datetime) -> int:
    """KAN-1575: Standtage are Swiss calendar days — the Swiss date of `until` minus the Swiss date
    of `since` (for a recorded purchase, `since` is the start of its Swiss day, so its date is the
    purchase date), whatever the time of day. Elapsed 24-hour periods differ from it by one across
    a daylight-saving change (a car bought in summer time counted one too many in a winter
    evening's last hour). Never below zero. The grid's filters, sort and figures read the same
    (`services/stock_grid.py::on_lot_for_at_least`, `services/stock_list.py`)."""

    zone = session_zone()
    return max((until.astimezone(zone).date() - since.astimezone(zone).date()).days, 0)


def compute_ageing_bucket(item: StockItem) -> AgeingBucket | None:
    """The fixed colour cue (AgeingBucket; PRD-Stock data model, revised
    2026-08-16) over `compute_days_in_stock` — None for a pipeline car."""

    days = compute_days_in_stock(item)
    if days is None:
        return None
    if days <= AGEING_GREEN_MAX_DAYS:
        return AgeingBucket.GREEN
    if days <= AGEING_AMBER_MAX_DAYS:
        return AgeingBucket.AMBER
    return AgeingBucket.RED


def derived_read_fields(item: StockItem) -> dict[str, object]:
    """The read's fields computed on read, never stored — every route that
    answers a `StockItemRead` copies these onto it."""

    return {
        "ageing_bucket": compute_ageing_bucket(item),
        "days_in_stock": compute_days_in_stock(item),
        "odometer_below_earlier": odometer_below_earlier(item),
    }


def get_stock_item_or_404(db: Session, tenant_id: uuid.UUID, stock_item_id: uuid.UUID) -> StockItem:
    """A deleted car is 404 as one that never was (KAN-926), here and in every route and public getter built on it."""

    item = db.scalar(
        select(StockItem).where(StockItem.id == stock_item_id, StockItem.tenant_id == tenant_id, not_deleted())
    )
    if item is None:
        raise NotFoundError(f"Stock item {stock_item_id} was not found.")
    return item


def get_stock_numbers(
    db: Session, *, tenant_id: uuid.UUID, stock_item_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, str]:
    """KAN-157: the stock number of each of the tenant's items among
    `stock_item_ids` — plain data for Sales' label backfill. An id naming no
    item of the tenant is absent from the answer. A SELECT only."""

    ids = set(stock_item_ids)
    if not ids:
        return {}
    rows = db.execute(
        select(StockItem.id, StockItem.stock_number).where(StockItem.tenant_id == tenant_id, StockItem.id.in_(ids))
    ).all()
    return {row.id: row.stock_number for row in rows}


def is_stock_item_purchased(db: Session, *, tenant_id: uuid.UUID, stock_item_id: uuid.UUID) -> bool:
    """KAN-146: whether this dealership holds the stock item as bought now —
    `is_invoiceable`, the fact `inventory.stock_item.purchased` and
    `inventory.stock_item.storno` replicate (ADR-052). Sales' storno consumer
    re-reads it because delivery is unordered. A SELECT only; an item of
    another dealership, or none, is False."""

    return bool(
        db.scalar(
            select(StockItem.is_invoiceable).where(StockItem.id == stock_item_id, StockItem.tenant_id == tenant_id)
        )
    )


def get_stock_item_for_update_or_404(db: Session, tenant_id: uuid.UUID, stock_item_id: uuid.UUID) -> StockItem:
    """KAN-429: the item locked until the caller commits, as Sales' offer
    and contract routes load theirs (KAN-311). Every route that checks
    If-Match against the item loads it this way, so two saves sent with the
    same version run one after the other and the second is refused as
    stale; unlocked, both passed the check and the later one overwrote the
    first. The item is the first row these routes lock — the reservation
    writers take the same single row; the purchase draft's routes and the
    booking lock the car's draft row after it (KAN-1265 PR 13a) — so no lock
    order can cross. FOR NO
    KEY UPDATE: it conflicts with every other writer of the row but not with
    the child rows (options, ledger, media) others insert against it. A
    function of its own, not a flag on the read above, so a read stays a
    read (tests/architecture/test_adr_047_no_shared_transaction.py)."""

    item = db.scalar(
        select(StockItem)
        .where(StockItem.id == stock_item_id, StockItem.tenant_id == tenant_id, not_deleted())
        .with_for_update(key_share=True)
    )
    if item is None:
        raise NotFoundError(f"Stock item {stock_item_id} was not found.")
    return item


def _item_in_stock_with_vin(
    db: Session, *, tenant_id: uuid.UUID, vin: str, excluding: uuid.UUID | None = None
) -> StockItem | None:
    """KAN-111: the dealership's item holding this VIN that has not left
    stock — what `uq_stock_item_tenant_id_iso_vin_in_stock` allows at most
    one of for an ISO VIN (KAN-535: a chassis number counts by its record,
    `_item_in_stock_with_vehicle`). An item that left stock (invoiced, FR-I-12) does not count; a
    storno'd one still does (Anto, 2026-10-07), and so does a pipeline item
    created with its VIN (KAN-554). `excluding` leaves out the item being
    promoted, which holds its own VIN already when it was created with one."""

    query = select(StockItem).where(
        StockItem.tenant_id == tenant_id, StockItem.vin == vin, StockItem.left_stock_at.is_(None), not_deleted()
    )
    if excluding is not None:
        query = query.where(StockItem.id != excluding)
    return db.scalar(query)


def _item_in_stock_with_vehicle(
    db: Session, *, tenant_id: uuid.UUID, vehicle_id: uuid.UUID, excluding: uuid.UUID | None = None
) -> StockItem | None:
    """KAN-535: the dealership's item holding this vehicle-mdm record that has
    not left stock — a pre-1981 car with a chassis number is in stock at most
    once by its record (`uq_stock_item_tenant_id_chassis_vehicle_in_stock`),
    since its number alone may be another make's car too."""

    query = select(StockItem).where(
        StockItem.tenant_id == tenant_id, StockItem.vehicle_id == vehicle_id, StockItem.left_stock_at.is_(None)
    )
    if excluding is not None:
        query = query.where(StockItem.id != excluding)
    return db.scalar(query)


def configuration_vin_differs(configuration_vin: str | None, vin: str | None) -> bool:
    """KAN-463, KAN-510: the configuration names one car and the stock item
    (or the VIN typed for it) another. Only when both carry one: a
    configuration without a VIN (a factory order, `build`) takes the car's.
    Compared in the one spelling (`normalise_vin`, KAN-244), so a VIN typed
    in lower case or in groups is the same VIN."""

    if configuration_vin is None or vin is None:
        return False
    return normalise_vin(configuration_vin) != normalise_vin(vin)


def configuration_vin_differs_error(*, field: str = "configurationId") -> UnprocessableEntityError:
    """KAN-463: a configuration whose VIN is not the stock item's describes
    another car; linking it would show that car's technical data. `field`
    names what the request got wrong: the configuration it links, or (purchase
    booking, KAN-510) the VIN it typed."""

    return UnprocessableEntityError(
        "The configuration's VIN is not this stock item's VIN.",
        details={"field": field, "reason": "configuration_vin_differs"},
    )


def _lock_configuration(db: Session, *, tenant_id: uuid.UUID, configuration_id: uuid.UUID) -> None:
    """KAN-509: pg_advisory_xact_lock on a 64-bit key derived from (tenant,
    configuration), released by the transaction's commit or rollback. Create
    and attach take it before they look for another holder, so two writers
    linking one configuration to two items run one after the other and the
    second sees the first's item. KAN-1558: they take it before they read the
    configuration, and always before `stock_holding.lock_vin`: a VIN typed on
    it meanwhile (`configuration_vin.py`, the same two locks in the same
    order) is the one they judge, and the two never deadlock. SQLite (the fast local lane, ADR-011) has
    no advisory locks and serialises writers on its own, so this is a no-op
    there. Same idiom as app.inventory.services.reservation.lock_contract.
    """

    if db.get_bind().dialect.name != "postgresql":
        return
    digest = hashlib.sha256(f"inventory.configuration:{tenant_id}:{configuration_id}".encode()).digest()
    key = int.from_bytes(digest[:8], "big", signed=True)
    db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": key})


CONFIGURATION_INDEX = "uq_stock_item_tenant_id_configuration_id"


def _raise_if_configuration_taken(
    db: Session, exc: IntegrityError, *, tenant_id: uuid.UUID, configuration_id: uuid.UUID | None
) -> None:
    """KAN-513: the partial unique index `uq_stock_item_tenant_id_configuration_id`
    refused the write — the same 409 as the check under the lock."""

    if configuration_id is None or CONFIGURATION_INDEX not in str(exc.orig):
        return
    holder = db.scalar(
        select(StockItem)
        .where(StockItem.tenant_id == tenant_id, StockItem.configuration_id == configuration_id, not_deleted())
        .limit(1)
    )
    if holder is not None:
        raise configuration_held_conflict(holder) from None


def _check_configuration_not_held(db: Session, *, tenant_id: uuid.UUID, configuration_id: uuid.UUID) -> None:
    """KAN-509 (FR-C-11): a configuration is one car's technical data, so
    two stock items never share one — editing it would change both cars.
    Only another *stock item* holding it is refused: the same configuration
    legitimately has an offer, a contract and that one item as hosts
    (FR-I-02). The caller holds `_lock_configuration`."""

    held_by = db.scalar(
        select(StockItem)
        .where(StockItem.tenant_id == tenant_id, StockItem.configuration_id == configuration_id, not_deleted())
        .order_by(StockItem.created_at)
        .limit(1)
    )
    if held_by is not None:
        raise configuration_held_conflict(held_by)


def configuration_held_conflict(held_by: StockItem) -> ConflictError:
    """KAN-509/KAN-513: the one 409 for a configuration another stock item
    of the Betrieb holds — the check under the lock and the unique index."""

    return ConflictError(
        f"This configuration already belongs to stock item {held_by.stock_number}.",
        details={
            "reason": "configuration_held_by_stock_item",
            "stockItemId": str(held_by.id),
            "stockNumber": held_by.stock_number,
        },
    )


def _check_vin_not_in_stock(db: Session, *, tenant_id: uuid.UUID, vin: str, excluding: uuid.UUID | None = None) -> None:
    """Refuse before writing, so the ordinary duplicate is a 409 with a
    reason. Two writers can still race past it; the unique index then
    refuses, and the callers map that to the same 409."""

    held_by = _item_in_stock_with_vin(db, tenant_id=tenant_id, vin=vin, excluding=excluding)
    if held_by is not None:
        raise _vin_already_in_stock(held_by)


def _build_and_flush_stock_item(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    data: StockItemCreate,
    actor_id: uuid.UUID | None,
    pipeline_ref: str | None,
    origin: dict[str, str] | None = None,
    configuration_label: str | None = None,
    configuration_facts: ConfigurationFacts = ConfigurationFacts(),
) -> StockItem:
    """The commit-free core, shared by create_stock_item (HTTP path, owns
    its own commit) and app.inventory.services.pipeline's consumer path
    (WP-7 PR-2, whose commit must be the SAME transaction as the outbox
    consumer harness's ProcessedEvent row — app.core.consumer's own "one
    rule": the side effect and its processed_event row are written
    together, or not at all).
    """

    item = StockItem(
        tenant_id=tenant_id,
        stock_number=allocate_stock_number(db, tenant_id),
        # Every item is created without a vehicle-mdm record: a car not yet
        # bought has none (ADR-045, ADR-103; KAN-554, Anto 2026-11-05, option
        # A). Promotion at purchase booking gives it one. StockItemCreate
        # refuses a vehicleId without a VIN (KAN-324) and create_stock_item
        # drops one sent with a VIN.
        vehicle_id=data.vehicle_id,
        vin=data.vin,
        # ADR-117 (2), KAN-556: a configured car is named by its
        # configuration's label — the client's text is not read — and the
        # name follows the configuration from here on (attach, the nightly
        # refresh). An item without a configuration keeps its own text.
        vehicle_label=(
            configuration_label
            if data.configuration_id is not None and configuration_label is not None
            else data.vehicle_label
        ),
        condition=data.condition,
        location_id=data.location_id,
        # KAN-739: the location's name beside its id (rule 2), read through
        # platform's public door; another Betrieb's location is 422.
        location_label=location_label_for(db, tenant_id=tenant_id, location_id=data.location_id),
        location_label_refreshed_at=utcnow() if data.location_id is not None else None,
        odometer_km=data.odometer_km,
        # KAN-1310 (ADR-439): the configuration's colour and body are the car's.
        exterior_colour=configuration_facts.exterior_colour,
        body_style=configuration_facts.body_style,
        list_price=data.list_price,
        effective_price=data.effective_price,
        first_registration_date=data.first_registration_date,
        # KAN-1263: the used car's facts, stored as sent (null when not recorded).
        last_mfk_date=data.last_mfk_date,
        previous_owner_count=data.previous_owner_count,
        service_book_complete=data.service_book_complete,
        internal_note=data.internal_note,
        pipeline_ref=pipeline_ref,
        configuration_id=data.configuration_id,
        configuration_label=configuration_label if data.configuration_id is not None else None,
        configuration_label_refreshed_at=utcnow() if data.configuration_id is not None else None,
        # ADR-103, ADR-116 (KAN-554): every create lands in pipeline, a VIN
        # given with it included. Purchase booking (purchase.record_purchase)
        # is the only path to in_stock.
        lifecycle_status=LifecycleStatus.PIPELINE,
        in_stock_at=None,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(item)
    db.flush()

    publish(
        db,
        stock_item_event(
            item,
            "inventory.stock_item.added",
            {
                "stockNumber": item.stock_number,
                "vehicleLabel": item.vehicle_label,
                **({"configurationId": str(item.configuration_id)} if item.configuration_id is not None else {}),
                **(origin or {}),
            },
        ),
    )
    return item


def mark_purchased_if_ready(db: Session, item: StockItem, *, promoted: bool) -> bool:
    """WP-7 PR-5 (ADR-052): the dealership cannot invoice a vehicle it has
    not bought (Anto, 2026-10-04 — the gate is at invoicing, not at contract
    confirmation; KAN-100). A stock item becomes invoiceable the moment
    BOTH facts are true — VIN known (lifecycle_status=in_stock) and the
    purchase is booked (purchase_price set) — whichever of the two
    completes second. Called from both promote_and_flush (PR-2) and
    record_purchase (PR-3); since KAN-446 a pipeline item's purchase promotes
    it first, so record_purchase is the one that flips it. Idempotent: a no-op past
    the first time. Returns True iff it just flipped is_invoiceable and
    emitted the event — callers decide whether to commit.

    `promoted` (KAN-1643): whether this same write gave the car its record, so
    a `vin_assigned` fact names the km already; a car booked again after its
    storno has its record, and only this fact names the km.
    """

    if item.is_invoiceable:
        return False
    if item.lifecycle_status != LifecycleStatus.IN_STOCK or item.purchase_price is None:
        return False

    item.is_invoiceable = True
    db.flush()
    publish(
        db,
        stock_item_event(
            item,
            "inventory.stock_item.purchased",
            {
                "stockNumber": item.stock_number,
                "vehicleId": str(item.vehicle_id) if item.vehicle_id else None,
                "purchaseDate": item.purchase_date.isoformat() if item.purchase_date else None,
                "purchasedBy": str(item.updated_by) if item.updated_by else None,
                # KAN-1643 (additive): what Vehicle's record of a car booked again learns the km from.
                "odometerKm": item.odometer_km,
                "promoted": promoted,
                **pipeline_origin(item.pipeline_ref),
                **trade_in_seller_fields(item),
            },
        ),
    )
    return True


def pipeline_origin(pipeline_ref: str | None) -> dict[str, str]:
    """The contract a contract's confirmation created this item for, read back
    from its `pipeline_ref` (`contract:<id>:manual` / `contract:<id>:trade_in`,
    services/pipeline.py) as the same `originContractId` / `originRole` keys
    `inventory.stock_item.added` carries (KAN-144). Empty for any other item."""

    if not pipeline_ref:
        return {}
    parts = pipeline_ref.split(":")
    if len(parts) != 3 or parts[0] != "contract" or parts[2] not in _PIPELINE_ORIGIN_ROLES:
        return {}
    try:
        contract_id = uuid.UUID(parts[1])
    except ValueError:
        return {}
    return {"originContractId": str(contract_id), "originRole": _PIPELINE_ORIGIN_ROLES[parts[2]]}


_PIPELINE_ORIGIN_ROLES = {"manual": "manual_configuration", "trade_in": "trade_in"}


def trade_in_ref(contract_id: uuid.UUID) -> str:
    """The `pipeline_ref` of the car a contract's confirmation takes in for its trade-in."""

    return f"contract:{contract_id}:trade_in"


def apply_trade_in_seller(item: StockItem, *, contact_id: str | None, signed_at: str | None) -> None:
    """KAN-632: a trade-in's pipeline item keeps who traded the car in and
    when the contract was signed, as `sales.contract.confirmed` named them —
    both or neither (a confirmation published before KAN-632 names neither)."""

    if not contact_id or not signed_at:
        return
    item.trade_in_contact_id = uuid.UUID(contact_id)
    item.trade_in_signed_at = dt.datetime.fromisoformat(signed_at)


def apply_trade_in_vin(item: StockItem, *, vin: object) -> None:
    """KAN-536: a trade-in's pipeline item keeps the VIN its contract holds
    (`tradeIn.vin` of `sales.contract.confirmed`), in the one spelling, when a
    purchase can be booked with it: a VIN, or a pre-1981 chassis number, held
    only with its configuration (KAN-746), whose number decides at booking.
    Without one (published before KAN-536, none held) the item keeps none."""

    if not isinstance(vin, str):
        return
    normalised = normalise_vin(vin)
    if is_valid_vin(normalised) or is_chassis_number_spelling(normalised):
        item.trade_in_vin = normalised


def trade_in_vin_differs(item: StockItem, *, configuration_vin: str | None, vin: str) -> bool:
    """KAN-536 (Anto, 2026-11-12, option A): the VIN typed at purchase booking
    is not the one the trade-in's contract holds. Only while the item's
    configuration carries no VIN: one that does is the car's technical data
    and decides alone (`configuration_vin_differs`, KAN-510) — it is where a
    wrong VIN is corrected («Konfiguration bearbeiten»), which the signed
    contract's cannot be, so the two never have to agree."""

    if item.trade_in_vin is None or configuration_vin is not None:
        return False
    return normalise_vin(item.trade_in_vin) != normalise_vin(vin)


def trade_in_vin_differs_error() -> UnprocessableEntityError:
    return UnprocessableEntityError(
        "The VIN is not the one the trade-in's contract holds.",
        details={"field": "vin", "reason": "trade_in_vin_differs"},
    )


def trade_in_seller_fields(item: StockItem) -> dict[str, str]:
    """KAN-632: the trade-in's seller as the item's purchase and storno events
    carry it (`tradeInContactId`, `tradeInSignedAt`, the same keys on both)
    — what the contact context records the former owner from. Empty for an
    item that keeps none: anything but a trade-in, or one created before
    KAN-632 and not backfilled (its trade-in event then dead-letters in the
    contact context, KAN-674)."""

    if item.trade_in_contact_id is None or item.trade_in_signed_at is None:
        return {}
    return {
        "tradeInContactId": str(item.trade_in_contact_id),
        "tradeInSignedAt": item.trade_in_signed_at.isoformat(),
    }


def create_stock_item(
    db: Session, *, tenant_id: uuid.UUID, data: StockItemCreate, actor_id: uuid.UUID | None
) -> StockItem:
    price_rules.refuse_stock_prices_not_positive(data.model_dump())  # KAN-920
    refuse_last_mfk_in_future(data.last_mfk_date)  # KAN-1263
    configuration_label = None
    configuration_facts = ConfigurationFacts()
    configuration_vin: str | None = None
    if data.configuration_id is not None:
        # FR-C-13: both modes are legitimate here — `build` for a factory
        # order, `record` for a car being bought in. Keeping `record` is what
        # makes the offer workspace's `build`-only rule safe: a used car
        # bought but not yet received is this pipeline item, which Path A
        # finds. 404 for another tenant's configuration.
        _lock_configuration(db, tenant_id=tenant_id, configuration_id=data.configuration_id)
        configuration = get_configuration_for_host(db, tenant_id=tenant_id, configuration_id=data.configuration_id)
        configuration.require_mode(host="stock pipeline", allowed=(CONFIGURATION_MODE_BUILD, CONFIGURATION_MODE_RECORD))
        configuration.require_brand_and_model()  # KAN-955
        # KAN-463: the configuration is the car's technical data, so one
        # that names another car is refused, as on «Konfiguration zuordnen».
        if configuration_vin_differs(configuration.vin, data.vin):
            raise configuration_vin_differs_error()
        configuration_label = configuration.label
        configuration_facts = ConfigurationFacts.of_host_view(configuration)
        configuration_vin = configuration.vin
    # KAN-1292: the name the car is created with — its configuration's label,
    # else the text sent — is never blank.
    refuse_blank_vehicle_label(configuration_label if configuration_label is not None else data.vehicle_label)
    if data.vin is not None:
        _check_vin_not_in_stock(db, tenant_id=tenant_id, vin=data.vin)
    # KAN-1263 (Anto's ruling 5): the car is checked whatever the client sent
    # — without `vin`, by its configuration's ISO VIN, which is never copied
    # onto the item (the item reads as before, ADR-116).
    stock_holding.refuse_car_already_held(
        db, tenant_id=tenant_id, vin=data.vin, configuration_vin=configuration_vin, configuration_id=data.configuration_id
    )
    if data.configuration_id is not None:
        # KAN-509: after the VIN check, so the same car posted twice is still
        # refused as `vin_already_in_stock`, the refusal that names it.
        _check_configuration_not_held(db, tenant_id=tenant_id, configuration_id=data.configuration_id)
    # KAN-554 (ADR-116; Anto, 2026-11-05, option A): a VIN given on create is
    # stored (normalised and validated by StockItemCreate, KAN-244) on a
    # pipeline item, and nothing is written to vehicle-mdm — a car not yet
    # bought has no record there (ADR-045, ADR-103). Purchase booking promotes
    # it (FR-V-04) and resolves its record then. A client's vehicleId is
    # ignored, as since KAN-244: the record is found from the VIN, at promotion.
    data = data.model_copy(update={"vehicle_id": None})
    try:
        item = _build_and_flush_stock_item(
            db,
            tenant_id=tenant_id,
            data=data,
            actor_id=actor_id,
            pipeline_ref=None,
            configuration_label=configuration_label,
            configuration_facts=configuration_facts,
        )
    except IntegrityError as exc:
        # KAN-111: another writer took this VIN into stock after the check.
        db.rollback()
        held_by = _item_in_stock_with_vin(db, tenant_id=tenant_id, vin=data.vin) if data.vin is not None else None
        if held_by is not None:
            raise _vin_already_in_stock(held_by) from None
        # KAN-513: a writer outside the lock took the configuration.
        _raise_if_configuration_taken(db, exc, tenant_id=tenant_id, configuration_id=data.configuration_id)
        raise
    db.commit()
    db.refresh(item)
    return item


def refuse_blank_vehicle_label(label: str | None) -> None:
    """KAN-1292: a stock car always has a name. `vehicle_label` is NOT NULL,
    and a blank or whitespace-only text is no name either: refused at the
    write (create and PATCH), as the column refuses null."""

    if label is None or not label.strip():
        raise UnprocessableEntityError(
            "A stock vehicle's name (vehicleLabel) must not be blank.",
            details={"reason": "vehicle_label_blank", "field": "vehicleLabel"},
        )


def refuse_last_mfk_in_future(last_mfk_date: dt.date | None) -> None:
    """KAN-1263: «Letzte MFK» is an inspection that took place — a day after
    today's Swiss day is refused at the write (create and PATCH); today is
    accepted."""

    if last_mfk_date is not None and last_mfk_date > today_in_session_zone()[0]:
        raise UnprocessableEntityError(
            "The last MFK (lastMfkDate) cannot be in the future.",
            details={"reason": "last_mfk_date_in_future", "field": "lastMfkDate"},
        )


def update_stock_item(db: Session, *, item: StockItem, data: StockItemUpdate, actor_id: uuid.UUID | None) -> StockItem:
    changes = data.model_dump(exclude_unset=True)
    price_rules.refuse_stock_prices_not_positive(changes)  # KAN-920: implausible is asked on screen, never refused
    if "vehicle_label" in changes:
        refuse_blank_vehicle_label(changes["vehicle_label"])  # KAN-1292
    refuse_last_mfk_in_future(changes.get("last_mfk_date"))  # KAN-1263
    # ADR-117 (2), KAN-556: a configured car's name is its configuration's
    # label and follows it; a PATCH may resend it unchanged, never set another.
    if (
        item.configuration_id is not None
        and "vehicle_label" in changes
        and changes["vehicle_label"] != item.vehicle_label
    ):
        raise UnprocessableEntityError(
            "This car's name is its configuration's label and follows it; change the configuration instead.",
            details={"reason": "vehicle_label_follows_configuration", "field": "vehicleLabel"},
        )
    refuse_other_configuration_facts(db, item=item, changes=changes)  # KAN-1310: its colour and body too
    # KAN-926 (FR-I-21, K-11): a condition changes only through «Zustand
    # ändern», which takes the reason, keeps K-11's path and audits it. The
    # PATCH may resend the condition the car has, never another (it carried
    # one since KAN-432, a way round all three).
    if "condition" in changes and changes["condition"] != item.condition:
        raise UnprocessableEntityError(
            "A condition changes through «Zustand ändern», with a reason.",
            details={"reason": "condition_change_needs_reason", "field": "condition"},
        )
    changes.pop("condition", None)
    # KAN-553 (ADR-115): a price, colour or odometer change reaches the open
    # offers and pending contracts on this car.
    commercial_before = commercial_change.commercial_state(db, item)
    if "location_id" in changes:
        # KAN-739: the id never moves without its name (rule 2).
        location_id = changes.pop("location_id")
        if location_id != item.location_id:
            set_location(db, item, location_id)
    for field, value in changes.items():
        setattr(item, field, value)
    item.updated_by = actor_id
    item.version += 1
    db.flush()
    commercial_change.publish_if_changed(db, item=item, before=commercial_before, actor_id=actor_id)
    website_listing.restate_if_listed(db, item)
    db.commit()
    db.refresh(item)
    return item


def attach_configuration(
    db: Session, *, item: StockItem, configuration_id: uuid.UUID, actor_id: uuid.UUID | None
) -> StockItem:
    """KAN-463 — «Konfiguration zuordnen»: link the configuration the
    configurator produced to an item that has none (one the retired
    hand-typed intake created), so the car gets its technical data. Both
    modes, as on the pipeline intake (FR-C-13); 404 for another tenant's
    configuration. Refused when the item already has one (409
    `configuration_already_linked`: a configuration is replaced by editing
    it, never by linking another), when it names no brand or model (KAN-955),
    when both carry a VIN and they differ
    (422 `configuration_vin_differs`: it would describe another car),
    when another stock item holds it (409 `configuration_held_by_stock_item`,
    KAN-509), and when its VIN is another held car's (409
    `vin_already_in_stock`, KAN-1558). Allowed on an item that has left stock too: its record keeps the car's
    data, and it is no second car in stock, so its VIN is not asked about.
    Audited; the caller has checked If-Match."""

    if item.configuration_id is not None:
        raise ConflictError(
            "This stock item already has a configuration.",
            details={"reason": "configuration_already_linked", "configurationId": str(item.configuration_id)},
        )
    _lock_configuration(db, tenant_id=item.tenant_id, configuration_id=configuration_id)
    configuration = get_configuration_for_host(db, tenant_id=item.tenant_id, configuration_id=configuration_id)
    configuration.require_mode(host="stock pipeline", allowed=(CONFIGURATION_MODE_BUILD, CONFIGURATION_MODE_RECORD))
    configuration.require_brand_and_model()  # KAN-955
    if configuration_vin_differs(configuration.vin, item.vin):
        raise configuration_vin_differs_error()
    _check_configuration_not_held(db, tenant_id=item.tenant_id, configuration_id=configuration.id)
    if item.left_stock_at is None:
        stock_holding.refuse_car_already_held(
            db,
            tenant_id=item.tenant_id,
            vin=None,
            configuration_vin=configuration.vin,
            configuration_id=configuration.id,
            item_id=item.id,
        )
    item.configuration_id = configuration.id
    # Rule 2's three columns: the label is a copy of the configuration's,
    # refreshed now — and the car's name follows it from now on (ADR-117 (2),
    # KAN-556), the text the retired hand-typed intake stored replaced.
    previous_vehicle_label = item.vehicle_label
    commercial_before = commercial_change.commercial_state(db, item)
    item.configuration_label = configuration.label
    item.configuration_label_refreshed_at = utcnow()
    item.vehicle_label = configuration.label
    replaced, replaced_by = ConfigurationFacts.of_host_view(configuration).apply_to(item)  # KAN-1310
    item.updated_by = actor_id
    item.version += 1
    try:
        db.flush()
    except IntegrityError as exc:
        # KAN-513: a writer outside the lock took the configuration. The
        # request is refused, so its transaction is rolled back first.
        db.rollback()
        _raise_if_configuration_taken(db, exc, tenant_id=item.tenant_id, configuration_id=configuration.id)
        raise
    record_stock_item_audit(
        db,
        item_id=item.id,
        tenant_id=item.tenant_id,
        action=StockItemAuditAction.CONFIGURATION_ATTACHED,
        actor_id=actor_id,
        before={"configurationId": None, "vehicleLabel": previous_vehicle_label, **replaced},
        after={
            "configurationId": str(configuration.id),
            "configurationLabel": configuration.label,
            "vehicleLabel": configuration.label,
            **replaced_by,
        },
    )
    # KAN-270: the fact vehicle keeps a configuration a host took for good by.
    publish(
        db,
        stock_item_event(
            item,
            "inventory.stock_item.configuration_attached",
            {"stockNumber": item.stock_number, "configurationId": str(configuration.id)},
        ),
    )
    commercial_change.publish_if_changed(db, item=item, before=commercial_before, actor_id=actor_id)
    website_listing.restate_if_listed(db, item)
    db.commit()
    db.refresh(item)
    return item


def correct_vin(
    db: Session, *, item: StockItem, data: StockItemVinCorrectionRequest, actor_id: uuid.UUID | None
) -> StockItem:
    """«VIN korrigieren» (KAN-557): it lives in `services/stock_vin_correction.py` (KAN-1625); this name
    stays the API's door. Imported here, not at the top: that module builds on this one's VIN checks."""

    from app.inventory.services.stock_vin_correction import correct_vin as correct

    return correct(db, item=item, data=data, actor_id=actor_id)
