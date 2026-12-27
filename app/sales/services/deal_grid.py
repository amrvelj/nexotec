"""The Sales list's column registry (KAN-461 PR-4c; ADR-179, FR-UI-01, ADR-060: every column
sortable and filterable server-side). Each field «Offerten & Verträge» shows sorts and filters
through `app.core.list_query`; the grid reads which ones sort, its filter fields and its default
columns from `GET /v1/sales/deals/grid-schema`.

Every persisted column of `SalesDeal` is a registry column or on `DEAL_EXCLUDED_COLUMNS` with
the reason it is not one; `tests/sales/test_kan461_deal_grid.py` holds the two lists to the
model, so a new column fails until someone decides.

The status is worked out, never stored as the list shows it (a deferred expression on
`SalesDeal`): an offer's «open» and a contract's «pending» both read «Offen», so one «Offen»
finds both, and the column sorts in the order a deal passes it (open, confirmed, invoiced,
cancelled; ADR-375). The chips («Offerten», «Verträge», «Nicht zugewiesen», «Fahrzeug geändert»), the
search box and the incremental-sync parameter stay as they were; a filter is ANDed with them.

The margin and the deposit are private figures (ADR-370): while a request withholds one, it
neither sorts nor filters. Word columns sort under `nexotec_text_sort` (ADR-190, applied by `SortField`); the
numbers keep byte order.
"""

import enum

from app.core.list_query import ColumnSpec, GridSchemaRead, Registry, grid_schema
from app.core.permissions import MARGIN_FIGURE, SALES_FIGURE
from app.sales.models.deal import SalesDeal


class DealEntityType(str, enum.Enum):
    """`sales_deal.entity_type`: which record the row is today."""

    OFFER = "offer"
    CONTRACT = "contract"


class DealGridStatus(str, enum.Enum):
    """The status as the list shows it (`SalesDeal.grid_status`). A draft offer is never on the
    list (`services/deal.py`), so it is no option."""

    OPEN = "open"
    CONFIRMED = "confirmed"
    INVOICED = "invoiced"
    CANCELLED = "cancelled"


_L = "salesList.columns."

DEAL_COLUMNS: Registry = (
    ColumnSpec("number", SalesDeal.number, "text", _L + "number", default_visible=True),
    ColumnSpec(
        "entityType", SalesDeal.entity_type, "enum", _L + "type", default_visible=True,
        enum=DealEntityType, enum_label_prefix="salesEnums.entityType",
    ),
    ColumnSpec("contactLabel", SalesDeal.contact_label, "text", _L + "contact", default_visible=True),
    ColumnSpec("vehicleLabel", SalesDeal.vehicle_label, "text", _L + "vehicle", default_visible=True),
    ColumnSpec("grossPrice", SalesDeal.gross_price, "money", _L + "grossPrice", default_visible=True),
    ColumnSpec("ownerLabel", SalesDeal.owner_label, "text", _L + "owner", default_visible=True),
    ColumnSpec(
        "status", SalesDeal.grid_status, "enum", _L + "status", default_visible=True,  # type: ignore[attr-defined]
        enum=DealGridStatus, enum_label_prefix="salesEnums.dealStatus",
        sort_column=SalesDeal.grid_status_rank,  # type: ignore[attr-defined]
    ),
    ColumnSpec("vehicleChangedAt", SalesDeal.vehicle_changed_at, "datetime", _L + "vehicleChanged", default_visible=True),
    ColumnSpec("margin", SalesDeal.margin, "money", _L + "margin", default_visible=True, figure=MARGIN_FIGURE),
    ColumnSpec("updatedAt", SalesDeal.updated_at, "datetime", _L + "changed", default_visible=True),
    # ADR-060: every other fact of the deal, one click away.
    ColumnSpec("stockItemLabel", SalesDeal.stock_item_label, "text", _L + "stockNumber"),
    ColumnSpec("offerNumber", SalesDeal.offer_number, "text", _L + "offerNumber"),
    ColumnSpec("contractNumber", SalesDeal.contract_number, "text", _L + "contractNumber"),
    ColumnSpec("contractSignedAt", SalesDeal.contract_signed_at, "datetime", _L + "contractSignedAt"),
    ColumnSpec("documentsCount", SalesDeal.documents_count, "number", _L + "documentsCount"),
    # KAN-926: when the deal's car was deleted in Stock.
    ColumnSpec(
        "vehicleRemovedFromStockAt", SalesDeal.vehicle_removed_from_stock_at, "datetime", _L + "vehicleRemovedFromStock"
    ),
    # KAN-1375 (HO-01): the signed contract's agreed handover; the view «Übergaben» sorts by it.
    ColumnSpec("deliveryDate", SalesDeal.delivery_date, "date", _L + "deliveryDate"),
    ColumnSpec("deliveryTime", SalesDeal.delivery_time, "text", _L + "deliveryTime"),
    ColumnSpec("deliveryTentative", SalesDeal.delivery_tentative, "boolean", _L + "deliveryTentative"),
    # KAN-1376 (HO-02): the deposit asked for now, and whether its day has passed.
    ColumnSpec("depositAmount", SalesDeal.deposit_amount, "money", _L + "depositAmount", figure=SALES_FIGURE),
    ColumnSpec("depositDueDate", SalesDeal.deposit_due_date, "date", _L + "depositDueDate"),
    ColumnSpec("depositOverdue", SalesDeal.deposit_overdue, "boolean", _L + "depositOverdue"),  # type: ignore[attr-defined]
    # KAN-1378 (HO-04): whether a point of the contract's registration is still open.
    ColumnSpec("papersOpen", SalesDeal.papers_open, "boolean", _L + "papersOpen"),
    ColumnSpec("createdAt", SalesDeal.created_at, "datetime", _L + "createdAt"),
)

# ADR-060: each persisted column that is no grid column, with why. A new column of `SalesDeal`
# fails the registry test until it is a column or listed here.
DEAL_EXCLUDED_COLUMNS: dict[str, str] = {
    "id": "the row's identity (the offer's or the contract's id); the list opens the deal by it",
    "tenant_id": "the list's scope (rule 7; entity-private, ADR-029), the same for every row",
    "status": "shown by `status` as the list reads it (an offer's «open» and a contract's «pending» are one «Offen»)",
    "offer_id": "the offer's id; the row opens it, and `offerNumber` shows it",
    "contract_id": "the contract's id; the row opens it, and `contractNumber` shows it",
    "contact_id": "the contact's id; shown by `contactLabel`",
    "contact_locality": "never filled: the buyer's locality stays unfilled on the deal (ruled; .claude/rules/sales.md)",
    "contact_denorm_refreshed_at": "label-refresh bookkeeping (the three-column pattern)",
    "owner_user_id": "the seller's user id; shown by `ownerLabel` («—» is the unassigned queue, its chip)",
    "owner_label_refreshed_at": "label-refresh bookkeeping (the three-column pattern)",
    "created_by": "a user id with no label column; the deal's history names who created it",
    "updated_by": "a user id with no label column; the deal's history names who changed it",
}

DEFAULT_DEAL_SORT = (("updatedAt", "desc"),)
# KAN-1375 (H-11): the view «Übergaben» by the agreed day, undated last (the list sorts nulls last).
HANDOVER_VIEW_SORT = (("deliveryDate", "asc"), ("deliveryTime", "asc"))


def deal_grid_schema() -> GridSchemaRead:
    """The served schema of the Sales list, as `sales.public` hands it to the type generator
    (scripts/generate_openapi_schema.py; ADR-047)."""

    return grid_schema(DEAL_COLUMNS)
