"""The only surface other contexts may import from inventory. Import-linter's
contract allows `app.<other-context>` to import `app.inventory.public`, never
`app.inventory.models` / `app.inventory.services` / `app.inventory.api`
directly.

`reserve_for_contract`/`release` (PR-4, KAN-114) are Sales' cross-context
entries — each owns its own commit (ADR-047, Pattern B); the caller
supplies its own Idempotency-Key and calls from OUTSIDE its own
contract-write transaction. `reserve_for_contract` is idempotent by (item,
contract) rather than by key alone, so a retry after a compensating release
reserves again. `reserve` (key-replay idempotency) has no caller outside
inventory since KAN-114. Both `reserve` and `release` require the caller's
key; the HTTP endpoints use the service's own `*_without_key` entries,
because their IdempotentRoute holds the client's key (KAN-266).

`get_stock_item_pricing` (WP-8 PR-3) is a second, read-only Sales entry —
a plain dict, never an ORM row, matching app.vehicle.public's own
"getter returns a dict" posture for exactly the same reason: the caller
must not be able to hold or mutate an inventory object across a context
boundary. `get_stock_item_cost_basis` and `margin_amount` (KAN-1327,
ADR-433) are the one margin formula: what the car cost as it is now, and
the margin at a price, so Sales' offer and contract show the car page's
figure. Private figures (ADR-029). Sales re-reads the cost when Stock states a
purchase, its storno or `inventory.stock_item.cost_changed` (KAN-1067).
`get_stock_item_vehicle` (KAN-523) is a third: which vehicle-mdm
record (and VIN) a stock item is, so Sales can hand the sold car's plate on.
`get_stock_item_document_facts` (KAN-1329) is a fourth: which car it is, its
mileage, colour and chosen options, for Sales to freeze and print; plain values.
`referenced_configuration_ids` (KAN-270) is vehicle's: which of the
configurations it names a stock item holds, for its daily purge of the
configurations no host ever took. A SELECT only.
`refuse_configuration_vin_of_a_held_car` (KAN-1558, ADR-NEW-1558) is Vehicle's
configuration PATCH asking, through the composition root, whether a VIN may go
onto a configuration a stock car holds: a refusal or nothing. It writes
nothing; its locks are the caller's transaction's. `get_stock_numbers`
(KAN-157) is Sales' label backfill: stock numbers by id, plain data.
`commercial_changes_since` (KAN-928) is Sales' read, on reopening a cancelled
offer, of the commercial changes Stock stated about the car meanwhile (field
names and the latest time, from Stock's own published facts). `is_stock_item_purchased` (KAN-146) is Sales' storno consumer's re-read of the
purchase fact as it is now (delivery is unordered); a SELECT only, a bool.
`stock_item_deleted_at` (KAN-926) is Sales' read, on reopening or copying a deal,
of whether Stock deleted the car meanwhile, and when. A SELECT only, a timestamp.
`SALES_CONTRACT_PROJECTION_CONSUMERS` (KAN-630) is the worker's list of
Stock's consumers of Sales' contract facts; `apply_backfilled_contract` and
`record_backfill` are the projection backfill's writes
(scripts/backfill_inventory_sales_contract_projection.py), commit-free;
`backfill_recorded` (KAN-678) is whether a run of it has been committed —
the legacy transaction import re-runs it only then. A SELECT only, a bool.
`list_held_vehicle_records` (KAN-667) is the backfill of Vehicle's projection
of the records a Betrieb holds in stock (scripts/backfill_vehicle_stock_holding.py):
every item with a record that has not left stock, plain data, a SELECT only.
`list_promoted_stock_items` (KAN-1089) is the backfill of what Vehicle's record
learns from the purchase (scripts/backfill_vehicle_record_from_stock_purchase.py):
every promoted item with its configuration, mileage and promotion moment, plain
data, a SELECT only.
`last_stock_counters` (KAN-1335) is the number ranges' take-over of Stock's own
counter (scripts/continue_contract_and_stock_number_ranges.py): a SELECT only.

No mapped class leaves this module (KAN-123 step 3, ADR-162). What Sales',
Contacts' and Vehicle's nightly reconciliation checks against Stock's
`stock_item` table is built here (`stock_item_reference_check`,
`stock_item_exists`, `stock_item_reservation_exists`, `stock_item_prices_moved`,
`stock_item_cost_known`, `stock_item_was_deleted`,
`stock_item_differs_from_holding`, `purchased_stock_item_check`,
`held_stock_item_check`, and since KAN-225 the public stock projection's
`website_listing_exists`, `listed_on_website_check` and
`website_listing_revision_ahead`;
services/reconciliation_targets.py) and confined to
the reconciliation modules by an architecture test.
"""

from app.inventory.models.stock_item import LifecycleStatus, ReservationState, StockItemCondition
from app.inventory.ownership import InventoryOwnershipProvider
from app.inventory.services.commercial_change import CommercialChanges, commercial_changes_since
from app.inventory.services.configuration_label import (
    oldest_configuration_label_age_seconds,
    refresh_configuration_labels,
)
from app.inventory.services.configuration_reference import referenced_configuration_ids
from app.inventory.services.configuration_vin import refuse_configuration_vin_of_a_held_car
from app.inventory.services.data_export import InventoryExporter
from app.inventory.services.document_car_facts import get_stock_item_document_facts
from app.inventory.services.group_listing import get_stock_items_for_vehicles
from app.inventory.services.location_labels import (
    oldest_location_label_age_seconds as oldest_stock_location_label_age_seconds,
)
from app.inventory.services.location_labels import refresh_location_labels as refresh_stock_location_labels
from app.inventory.services.margin import get_stock_item_cost_basis, margin_amount
from app.inventory.services.pricing import get_stock_item_pricing
from app.inventory.services.reconciliation_targets import (
    held_stock_item_check,
    listed_on_website_check,
    purchased_stock_item_check,
    stock_item_cost_known,
    stock_item_differs_from_holding,
    stock_item_exists,
    stock_item_prices_moved,
    stock_item_reference_check,
    stock_item_reservation_exists,
    stock_item_vehicle_check,
    stock_item_was_deleted,
    website_listing_exists,
    website_listing_revision_ahead,
)
from app.inventory.services.reservation import release, reserve, reserve_for_contract
from app.inventory.services.sales_contract import CONSUMERS as SALES_CONTRACT_PROJECTION_CONSUMERS
from app.inventory.services.sales_contract import apply_backfilled_contract, backfill_recorded, record_backfill
from app.inventory.services.stock_grid import stock_item_grid_schema
from app.inventory.services.stock_item import get_stock_numbers, is_stock_item_purchased
from app.inventory.services.stock_item_deletion import stock_item_deleted_at
from app.inventory.services.stock_number import last_stock_counters
from app.inventory.services.supplier_labels import oldest_supplier_label_age_seconds, refresh_supplier_labels
from app.inventory.services.valuation import set_valuation_ref
from app.inventory.services.vehicle_link import (
    HeldVehicleRecord,
    PromotedStockItem,
    get_stock_item_vehicle,
    list_held_vehicle_records,
    list_promoted_stock_items,
    vehicles_named_by_stock_items,
)

__all__ = [
    "SALES_CONTRACT_PROJECTION_CONSUMERS",
    "CommercialChanges",
    "HeldVehicleRecord",
    "InventoryExporter",
    "InventoryOwnershipProvider",
    "LifecycleStatus",
    "PromotedStockItem",
    "ReservationState",
    "StockItemCondition",
    "apply_backfilled_contract",
    "backfill_recorded",
    "commercial_changes_since",
    "get_stock_item_cost_basis",
    "get_stock_item_document_facts",
    "get_stock_item_pricing",
    "get_stock_item_vehicle",
    "get_stock_items_for_vehicles",
    "get_stock_numbers",
    "held_stock_item_check",
    "is_stock_item_purchased",
    "last_stock_counters",
    "list_held_vehicle_records",
    "list_promoted_stock_items",
    "listed_on_website_check",
    "margin_amount",
    "oldest_configuration_label_age_seconds",
    "oldest_stock_location_label_age_seconds",
    "oldest_supplier_label_age_seconds",
    "purchased_stock_item_check",
    "record_backfill",
    "referenced_configuration_ids",
    "refresh_configuration_labels",
    "refresh_stock_location_labels",
    "refresh_supplier_labels",
    "refuse_configuration_vin_of_a_held_car",
    "release",
    "reserve",
    "reserve_for_contract",
    "set_valuation_ref",
    "stock_item_cost_known",
    "stock_item_deleted_at",
    "stock_item_differs_from_holding",
    "stock_item_exists",
    "stock_item_grid_schema",
    "stock_item_prices_moved",
    "stock_item_reference_check",
    "stock_item_reservation_exists",
    "stock_item_vehicle_check",
    "stock_item_was_deleted",
    "vehicles_named_by_stock_items",
    "website_listing_exists",
    "website_listing_revision_ahead",
]
