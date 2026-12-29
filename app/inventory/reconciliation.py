"""Inventory's outbound cross-context references (WP-7 PR-5; the
reserved_by_contract_id check added WP-8 PR-6; the cancelled-contract
record's two checks added KAN-158; the valuation pointer's two KAN-115; the
contract projection's four KAN-630).
Everything here is read-only — see app.core.reconciliation for the mechanism.

The invoicing-gate invariant (is_invoiceable vs. a real
finance.invoice.issued fact) is NOT a ReferenceCheck — it isn't a dangling
foreign key, it's a state-consistency check against an event, handled
per-event by app.inventory.services.invoicing_gate.
apply_finance_invoice_issued instead.
"""

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import ColumnElement, Select, and_, func, or_, select, union_all
from sqlalchemy.orm import Session, aliased

from app.contact.public import contact_is_merged, contact_reference_check
from app.core.base import utcnow
from app.core.reconciliation import ReconciliationRun, ReferenceCheck, RowsCheck, StateCheck, run_reconciliation
from app.inventory.models.cancelled_contract import InventoryCancelledContract
from app.inventory.models.marketplace_feed_due import MarketplaceFeedDue
from app.inventory.models.sales_contract import InventorySalesContract
from app.inventory.models.stock_item import StockItem, not_deleted
from app.inventory.models.stock_item_ledger import StockItemLedger
from app.inventory.models.stock_item_publishing import PublishingState, StockItemPublishing, TransmissionStatus
from app.inventory.models.stock_item_purchase_draft import StockItemPurchaseDraft
from app.inventory.models.website_listing import StockItemWebsiteListing
from app.inventory.services.feed_window import CAP as FEED_WINDOW_CAP
from app.inventory.services.feed_window import OVERDUE as FEED_OVERDUE
from app.inventory.services.stock_item import trade_in_ref
from app.platform.public import (
    NumberRangeDocumentType,
    actor_reference_checks,
    dealership_reference_check,
    location_reference_check,
    number_known_to_range_check,
    user_reference_check,
)
from app.sales.public import contract_differs_from_projection, contract_reference_check, unprojected_contract_check
from app.valuation.public import valuation_final_offer_differs, valuation_reference_check
from app.vehicle.public import (
    configuration_reference_check,
    configuration_untaken,
    configuration_vin_distinct_from,
    configuration_vin_of,
    vehicle_is_merged,
    vehicle_reference_check,
    vehicle_vin_distinct_from,
    vehicle_vin_of,
)

CONTEXT = "inventory"

# Every Inventory table with created_by / updated_by: each must name a
# platform user, or be null (KAN-243; see
# app.platform.public.actor_reference_checks). The ledger has created_by only.
ACTOR_TABLES = (StockItem, StockItemLedger, StockItemPublishing, StockItemWebsiteListing, StockItemPurchaseDraft)
# InventorySalesContract (KAN-630) carries no actor column: a consumer and a
# backfill write it, never a user.

# KAN-633: how long a host's `configuration_attached` fact may be in flight.
_OUTBOX_LAG_GRACE = dt.timedelta(hours=1)


def _unpublished_listing_still_at_marketplace() -> StateCheck:
    """KAN-718 (rule 10): a listing the dealer unpublished that the last
    feed the marketplace accepted still holds — under full delivery it is
    live there, and a buyer may contact the Betrieb about a car it no longer
    offers. Its empty feed was never delivered: no enabled connection, a
    failed or dead-lettered delivery, or a feed refused because another
    listing failed validation. A row whose last attempt failed is a finding
    at once — a later failed attempt moves `updated_at`, so an hour's grace
    on it could hide the row for good; one not yet attempted an hour after
    it last changed, so a feed in flight is not a finding. Monitors, never
    repairs: the next feed delivered for the channel clears it."""

    return StateCheck(
        label="stock_item_publishing unpublished but still held by the marketplace's last delivered feed",
        source_model=StockItemPublishing,
        source_row_id_column=StockItemPublishing.id,
        where=lambda: and_(
            StockItemPublishing.state != PublishingState.PUBLISHED,
            StockItemPublishing.at_marketplace.is_(True),
            or_(
                StockItemPublishing.transmission_status == TransmissionStatus.FAILED,
                StockItemPublishing.updated_at < utcnow() - _OUTBOX_LAG_GRACE,
            ),
        ),
    )


def _marketplace_feed_overdue() -> StateCheck:
    """KAN-1032 (rule 10): a feed the change consumers recorded as due that
    has not gone out 15 minutes after its window closed at the latest (the
    5-minute cap from the first change it holds). The worker is down, or the
    channel keeps refusing the delivery (`last_error` says why; the pass backs
    off up to an hour between attempts). Monitors, never repairs: the next
    delivery that goes out clears it."""

    return StateCheck(
        label="inventory_marketplace_feed_due not sent 15 minutes after its window closed",
        source_model=MarketplaceFeedDue,
        source_row_id_column=MarketplaceFeedDue.id,
        where=lambda: MarketplaceFeedDue.first_change_at < utcnow() - (FEED_WINDOW_CAP + FEED_OVERDUE),
    )


def _names_an_untaken_configuration() -> StateCheck:
    """KAN-633 (ADR-131, rule 10): the row names a configuration vehicle
    still counts as never taken (`first_taken_at` null) an hour after the
    row last changed — the host's `configuration_attached` fact was not
    consumed (dead-lettered, or the consumer is stuck), so vehicle's purge
    could delete it the day its safety net misses it. The hour is the
    outbox-lag grace: a fact in flight is not a finding. Vehicle names no
    host; each host reports its own rows. A configuration that no longer
    exists is the reference check's finding, not this one's."""

    return StateCheck(
        label="stock_item.configuration_id names a configuration vehicle has not stamped as taken",
        source_model=StockItem,
        source_row_id_column=StockItem.id,
        where=lambda: configuration_untaken(StockItem.configuration_id, correlate=StockItem)
        & (StockItem.updated_at < utcnow() - _OUTBOX_LAG_GRACE),
    )


def _vin_differs_from_its_vehicle() -> StateCheck:
    """KAN-557 (ADR-116 (3), rule 10): a car still in stock whose VIN is not
    its vehicle-mdm record's — three records describing two cars. «VIN
    korrigieren» rewrites both in two transactions; a failed compensation,
    an identity PATCH on the Vehicle 360, or a correction from before the
    action leaves this behind. A car that left stock keeps the VIN it was
    sold under (dated evidence) and is not reported."""

    return StateCheck(
        label="stock_item.vin differs from its vehicle_mdm.vin",
        source_model=StockItem,
        source_row_id_column=StockItem.id,
        where=lambda: vehicle_vin_distinct_from(StockItem.vehicle_id, StockItem.vin, correlate=StockItem)
        & StockItem.left_stock_at.is_(None),
    )


def _order_names_a_merged_contact() -> StateCheck:
    """KAN-1265 PR 9a-2 (rule 10): an order whose «Bestellt bei» names a merged
    contact. `inventory.contact_merged` moves it to the survivor; one left there
    (the consumer failed or never ran, or ran before it moved orders — 9a-1's
    moved only the booking's supplier — and a consumed `contact.merged` is not
    replayed) is reported, never moved by the nightly label job. Once the merge
    is older than the outbox-lag grace (the contact's last write, see
    `contact_is_merged`)."""

    return StateCheck(
        label="stock_item.ordered_from_contact_id names a merged contact",
        source_model=StockItem,
        source_row_id_column=StockItem.id,
        where=lambda: contact_is_merged(
            StockItem.ordered_from_contact_id, merged_before=utcnow() - _OUTBOX_LAG_GRACE
        ).correlate(StockItem),
    )


def _draft_on_a_bought_car() -> StateCheck:
    """KAN-1265 PR 13a (ruling pp; rule 10): a purchase draft on a car whose purchase is booked or that left
    stock. The booking removes the draft in its own transaction and leaving stock does too, so one held
    there is a write that slipped past them, reported, never removed here. A removed draft's emptied row
    (ADR-456) is no finding."""

    return StateCheck(
        label="stock_item_purchase_draft on a car bought or out of stock",
        source_model=StockItemPurchaseDraft,
        source_row_id_column=StockItemPurchaseDraft.id,
        where=lambda: and_(
            StockItemPurchaseDraft.removed_at.is_(None),
            select(StockItem.id)
            .where(
                StockItem.id == StockItemPurchaseDraft.stock_item_id,
                or_(StockItem.purchase_price.is_not(None), StockItem.left_stock_at.is_not(None)),
            )
            .exists(),
        ),
    )


def _draft_of_another_betrieb() -> StateCheck:
    """KAN-1265 PR 13a (rule 10): a purchase draft whose `tenant_id` is not its car's. Every write takes the
    tenant from the car it locks, so a mismatch is a write that slipped past that, reported here."""

    return StateCheck(
        label="stock_item_purchase_draft.tenant_id differs from its stock_item's",
        source_model=StockItemPurchaseDraft,
        source_row_id_column=StockItemPurchaseDraft.id,
        where=lambda: select(StockItem.id)
        .where(
            StockItem.id == StockItemPurchaseDraft.stock_item_id,
            StockItem.tenant_id != StockItemPurchaseDraft.tenant_id,
        )
        .exists(),
    )


def _names_a_merged_vehicle() -> StateCheck:
    """KAN-706 (FR-V-12, rule 10): a stock item whose `vehicle_id` names a
    vehicle-mdm record merged into another. The duplicate keeps its own VIN
    (the merge writes only `merged_into_vehicle_id`), so the VIN check above
    stays silent while the car's stock item and its live record have parted.
    Reported once the merge is older than the outbox-lag grace (the record's
    `updated_at`, which the merge's write stamps), so a merge Stock's own
    follow-up has not had time to apply is not a finding. Every item counts,
    sold ones too: the record a sold row names should still resolve to its car
    without a hop."""

    return StateCheck(
        label="stock_item.vehicle_id names a merged vehicle_mdm record",
        source_model=StockItem,
        source_row_id_column=StockItem.id,
        where=lambda: vehicle_is_merged(
            StockItem.vehicle_id, updated_before=utcnow() - _OUTBOX_LAG_GRACE, correlate=StockItem
        ),
    )


def _two_live_items_name_one_record() -> StateCheck:
    """KAN-524 (Anto, Q4 A; rule 10): two stock items of one Betrieb that have
    not left stock name one vehicle-mdm record. A merge is refused when the
    merging user's own Betrieb holds a live item on each record, but another
    Betrieb's double booking is never named (rule 7): the merge goes through,
    Stock's consumer moves the item (keeping its VIN, which the other item
    holds), and this check reports both rows to that Betrieb, whose manager
    sells or cancels one. A pipeline item without a record is not counted."""

    other = aliased(StockItem)
    return StateCheck(
        label="two live stock items of one business name one vehicle_mdm record",
        source_model=StockItem,
        source_row_id_column=StockItem.id,
        where=lambda: StockItem.vehicle_id.is_not(None)
        & StockItem.left_stock_at.is_(None)
        & select(other.id)
        .where(
            other.tenant_id == StockItem.tenant_id,
            other.vehicle_id == StockItem.vehicle_id,
            other.id != StockItem.id,
            other.left_stock_at.is_(None),
        )
        .correlate(StockItem)
        .exists(),
    )


# KAN-1805: the `pipeline_ref` every trade-in a contract's confirmation takes in carries,
# `contract:<id>:trade_in` (`trade_in_ref`): its two ends.
_TRADE_IN_REF_START, _TRADE_IN_REF_END = trade_in_ref(uuid.UUID(int=0)).split(str(uuid.UUID(int=0)))


def _two_held_items_carry_one_vin() -> StateCheck:
    """KAN-1805 (rule 10): two cars the Betrieb holds (not out of stock, not
    deleted) that carry one VIN — on the item itself, on its vehicle-mdm
    record or only on its configuration, in any pairing. Since KAN-1558 the
    four ways a VIN arrives refuse such a second car (ADR-503); this reports a
    pair that was there before, or came in another way. It reports both cars
    and never repairs: the Betrieb sells or deletes one.

    Left out, as `stock_holding.py` leaves them unasked: a pair of two trade-ins
    contracts' confirmations took in (one valuation may back several contracts,
    Anto, KAN-101), and anything that is not an ISO VIN — a pre-1981 chassis
    number is unique only with its make (KAN-535). VINs are compared upper-cased
    and trimmed, so a configuration's own spelling names the same car."""

    def held(vin: Any) -> Select[Any]:
        car_vin = func.upper(func.trim(vin))
        return select(
            StockItem.id.label("item_id"),
            StockItem.tenant_id.label("tenant_id"),
            (
                StockItem.pipeline_ref.startswith(_TRADE_IN_REF_START, autoescape=True)
                & StockItem.pipeline_ref.endswith(_TRADE_IN_REF_END, autoescape=True)
            ).label("trade_in"),
            car_vin.label("vin"),
        ).where(StockItem.left_stock_at.is_(None), not_deleted(), func.char_length(car_vin) == 17)

    def car_vins() -> Any:
        return union_all(
            held(StockItem.vin),
            held(vehicle_vin_of(StockItem.vehicle_id)),
            held(configuration_vin_of(StockItem.configuration_id)),
        ).subquery()

    def in_a_pair() -> ColumnElement[bool]:
        one, other = car_vins(), car_vins()
        pairs = select(one.c.item_id).join(
            other,
            and_(
                other.c.tenant_id == one.c.tenant_id,
                other.c.vin == one.c.vin,
                other.c.item_id != one.c.item_id,
                ~and_(one.c.trade_in.is_(True), other.c.trade_in.is_(True)),
            ),
        )
        return StockItem.id.in_(pairs)

    return StateCheck(
        label="two held stock items carry one VIN (on the item, its vehicle_mdm record or its configuration)",
        source_model=StockItem,
        source_row_id_column=StockItem.id,
        where=lambda: in_a_pair() & not_deleted(),
    )


def _vin_differs_from_its_configuration() -> StateCheck:
    """KAN-557 (KAN-544): a bought car still in stock whose configuration
    names another VIN — the configurator edited it away from the car's
    (before KAN-557 nothing refused that) or a correction's configuration leg
    failed. A configuration without a VIN (a factory order) names no car;
    a pipeline car never bought has no record yet and its configuration's VIN
    wins at booking (KAN-575), so neither is reported."""

    return StateCheck(
        label="stock_item.vin differs from its configuration's vin",
        source_model=StockItem,
        source_row_id_column=StockItem.id,
        where=lambda: configuration_vin_distinct_from(StockItem.configuration_id, StockItem.vin, correlate=StockItem)
        & StockItem.vehicle_id.is_not(None)
        & StockItem.left_stock_at.is_(None),
    )


def _projection_differs_from_its_contract() -> StateCheck:
    """KAN-630 (rule 10): Stock's projection row says something else than the
    contract it mirrors — status, Betrieb, whether the invoice was requested,
    the car it was requested for, or (KAN-928) how often it was reopened — although the contract last changed
    over an hour ago: a contract fact was missed (dead-lettered, or the
    consumer is stuck). The sweep and «Einkauf stornieren» would read the
    stale answer. A contract changed within the hour may still have its fact
    in flight, so it is not a finding yet.

    Latent, follow-up open (KAN-630 review): no contract fact carries
    INVOICED — «Rechnung anfordern» leaves the contract confirmed and Finance
    (WP-9) sets INVOICED, which nothing does today. Once it does, every
    invoiced contract whose row the consumers wrote (CONFIRMED) is reported
    here. Deliberately not masked: whether Stock learns INVOICED from a new
    fact or treats it as CONFIRMED is decided with Finance's invoice fact."""

    return StateCheck(
        label="inventory_sales_contract differs from its sales_contract",
        source_model=InventorySalesContract,
        source_row_id_column=InventorySalesContract.id,
        where=lambda: contract_differs_from_projection(
            InventorySalesContract.contract_id,
            tenant_id=InventorySalesContract.tenant_id,
            status=InventorySalesContract.status,
            invoice_requested_at=InventorySalesContract.invoice_requested_at,
            stock_item_id=InventorySalesContract.stock_item_id,
            reopen_count=InventorySalesContract.reopen_count,
            named_stock_item=(InventorySalesContract.named_stock_item_id, InventorySalesContract.named_stock_item_known),
            changed_before=utcnow() - _OUTBOX_LAG_GRACE,
        ).correlate(InventorySalesContract),
    )


def _contract_missing_from_the_projection() -> StateCheck:
    """KAN-630 (rule 10): a contract created over an hour ago that Stock's
    projection does not hold — its facts were all missed, or the projection
    backfill has not run since the deploy. The finding names the contract."""

    return unprojected_contract_check(
        label="sales_contract missing from inventory_sales_contract",
        grace=_OUTBOX_LAG_GRACE,
        projection=lambda contract_id, tenant_id: select(InventorySalesContract.id).where(
            InventorySalesContract.contract_id == contract_id,
            InventorySalesContract.tenant_id == tenant_id,
        ),
    )


CHECKS: list[ReferenceCheck | StateCheck | RowsCheck] = [
    _names_an_untaken_configuration(),
    _unpublished_listing_still_at_marketplace(),
    _vin_differs_from_its_vehicle(),
    _names_a_merged_vehicle(),
    _order_names_a_merged_contact(),
    _draft_on_a_bought_car(),
    _draft_of_another_betrieb(),
    _two_live_items_name_one_record(),
    _two_held_items_carry_one_vin(),
    _vin_differs_from_its_configuration(),
    _projection_differs_from_its_contract(),
    _contract_missing_from_the_projection(),
    contract_reference_check(
        label="inventory_sales_contract.contract_id -> sales_contract.id",
        source_model=InventorySalesContract,
        source_row_id_column=InventorySalesContract.id,
        source_fk_column=InventorySalesContract.contract_id,
    ),
    dealership_reference_check(
        label="inventory_sales_contract.tenant_id -> dealership.id",
        source_model=InventorySalesContract,
        source_row_id_column=InventorySalesContract.id,
        source_fk_column=InventorySalesContract.tenant_id,
    ),
    dealership_reference_check(
        label="stock_item.tenant_id -> dealership.id",
        source_model=StockItem,
        source_row_id_column=StockItem.id,
        source_fk_column=StockItem.tenant_id,
    ),
    vehicle_reference_check(
        label="stock_item.vehicle_id -> vehicle_mdm.id",
        source_model=StockItem,
        source_row_id_column=StockItem.id,
        source_fk_column=StockItem.vehicle_id,
        nullable=True,  # null while lifecycle_status='pipeline' (ADR-045)
    ),
    location_reference_check(
        label="stock_item.location_id -> location.id",
        source_model=StockItem,
        source_row_id_column=StockItem.id,
        source_fk_column=StockItem.location_id,
        nullable=True,
    ),
    contract_reference_check(
        label="stock_item.reserved_by_contract_id -> sales_contract.id",
        source_model=StockItem,
        source_row_id_column=StockItem.id,
        source_fk_column=StockItem.reserved_by_contract_id,
        nullable=True,  # only set while reservation_state='reserved'
    ),
    dealership_reference_check(
        label="inventory_marketplace_feed_due.tenant_id -> dealership.id",
        source_model=MarketplaceFeedDue,
        source_row_id_column=MarketplaceFeedDue.id,
        source_fk_column=MarketplaceFeedDue.tenant_id,
    ),
    _marketplace_feed_overdue(),
    dealership_reference_check(
        label="inventory_cancelled_contract.tenant_id -> dealership.id",
        source_model=InventoryCancelledContract,
        source_row_id_column=InventoryCancelledContract.id,
        source_fk_column=InventoryCancelledContract.tenant_id,
    ),
    contract_reference_check(
        label="inventory_cancelled_contract.contract_id -> sales_contract.id",
        source_model=InventoryCancelledContract,
        source_row_id_column=InventoryCancelledContract.id,
        source_fk_column=InventoryCancelledContract.contract_id,
    ),
    # C-F (KAN-10): the configuration it was built or captured in.
    configuration_reference_check(
        label="stock_item.configuration_id -> vehicle_configuration.id",
        source_model=StockItem,
        source_row_id_column=StockItem.id,
        source_fk_column=StockItem.configuration_id,
        nullable=True,
    ),
    # KAN-115 — the pointer a trade-in's pipeline item copies from its
    # valuation when Stock creates it (KAN-101, services/pipeline.py).
    valuation_reference_check(
        label="stock_item.valuation_ref_id -> valuation.id",
        source_model=StockItem,
        source_row_id_column=StockItem.id,
        source_fk_column=StockItem.valuation_ref_id,
        nullable=True,  # set only on a trade-in item whose contract carried a valuation
    ),
    # KAN-632 — who traded the car in, kept from Sales' confirmation for the
    # item's purchase and storno events.
    contact_reference_check(
        label="stock_item.trade_in_contact_id -> contact.id",
        source_model=StockItem,
        source_row_id_column=StockItem.id,
        source_fk_column=StockItem.trade_in_contact_id,
        nullable=True,  # set only on a trade-in's pipeline item created since KAN-632
    ),
    # KAN-465 — the supplier contact a purchase booking named.
    contact_reference_check(
        label="stock_item.supplier_contact_id -> contact.id",
        source_model=StockItem,
        source_row_id_column=StockItem.id,
        source_fk_column=StockItem.supplier_contact_id,
        nullable=True,  # null before a booking and on one booked before KAN-465
    ),
    # KAN-1265 PR 9a — whom the dealer ordered a car not yet bought from.
    contact_reference_check(
        label="stock_item.ordered_from_contact_id -> contact.id",
        source_model=StockItem,
        source_row_id_column=StockItem.id,
        source_fk_column=StockItem.ordered_from_contact_id,
        nullable=True,  # null until the dealer enters the order's supplier
    ),
    # KAN-1265 PR 13a — the supplier a purchase draft names (emptied once the draft is removed).
    contact_reference_check(
        label="stock_item_purchase_draft.supplier_contact_id -> contact.id",
        source_model=StockItemPurchaseDraft,
        source_row_id_column=StockItemPurchaseDraft.id,
        source_fk_column=StockItemPurchaseDraft.supplier_contact_id,
        nullable=True,  # null until a supplier is picked
    ),
    StateCheck(
        # A valuation is never edited after creation (ADR-066), so a copied
        # amount that differs from it — or is missing — is a copy gone wrong.
        label="stock_item.valuation_ref_amount differs from valuation.final_offer",
        source_model=StockItem,
        source_row_id_column=StockItem.id,
        where=lambda: valuation_final_offer_differs(StockItem.valuation_ref_id, amount=StockItem.valuation_ref_amount),
    ),
    user_reference_check(
        # KAN-1265 PR 6: who chose «Nicht inserieren»; null while the car is not marked.
        label="stock_item.not_for_listing_by -> user.id",
        source_model=StockItem,
        source_row_id_column=StockItem.id,
        source_fk_column=StockItem.not_for_listing_by,
        nullable=True,
    ),
    user_reference_check(
        # KAN-926: who deleted the car; null while it is not deleted, and for one the system deleted.
        label="stock_item.deleted_by -> user.id",
        source_model=StockItem,
        source_row_id_column=StockItem.id,
        source_fk_column=StockItem.deleted_by,
        nullable=True,
    ),
    user_reference_check(
        # KAN-1265 PR 13a: who began a purchase draft (rr); null for one a system wrote.
        label="stock_item_purchase_draft.started_by -> user.id",
        source_model=StockItemPurchaseDraft,
        source_row_id_column=StockItemPurchaseDraft.id,
        source_fk_column=StockItemPurchaseDraft.started_by,
        nullable=True,
    ),
    *actor_reference_checks(*ACTOR_TABLES),
    # --- every number is one the business's number range has handed out (KAN-1335) ---
    number_known_to_range_check(
        label="stock_item.stock_number is not a number the business's range has handed out",
        source_model=StockItem,
        source_row_id_column=StockItem.id,
        tenant_column=StockItem.tenant_id,
        number_column=StockItem.stock_number,
        document_type=NumberRangeDocumentType.STOCK_NUMBER,
    ),
]


def run(db: Session) -> ReconciliationRun:
    return run_reconciliation(db, context=CONTEXT, checks=CHECKS)
