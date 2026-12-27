"""The workshop order list's column registry (KAN-848; ADR-179, FR-UI-01,
`.claude/rules/ui-grid.md`: every column sortable server-side). Each field the
order list shows sorts and filters through `app.core.list_query`; the grid
reads which ones sort from `GET /v1/service-orders/grid-schema`.

The registry holds the fields `ServiceOrderSummary` carries. Every persisted
column of `ServiceOrder` is a registry column or on
`SERVICE_ORDER_EXCLUDED_COLUMNS` with the reason it is not one (ADR-060,
KAN-858); `tests/aftersales/test_kan858_order_grid_columns.py` holds the two lists to
the model, so a new column fails until someone decides. The list's filter
fields are the served schema's (`filterFieldsFromGridSchema` in the SPA).
«Wartet auf Antwort» is no column of the order — it is worked out from the
jobs' answers — and stays the chip it is.

Word columns sort under `nexotec_text_sort` (ADR-190, applied by
`SortField`); the order number is an identifier (`IDENTIFIER_TEXT` on its
column) and keeps byte order.
"""

from app.aftersales.models.service_order import ServiceOrder, ServiceOrderState
from app.aftersales.models.service_stay import WorkshopStatus
from app.core.list_query import ColumnSpec, GridSchemaRead, Registry, grid_schema

# KAN-815, KAN-891: «Kontrolle nicht bestanden» — a fail still open, read from the workshop-status projection.
_QUALITY_CHECK_FAILED = ServiceOrder.quality_check_failed  # type: ignore[attr-defined]

# KAN-862 (ADR-242): «VIN fehlt» — the order names no vehicle record yet, only its configuration.
_VIN_MISSING = ServiceOrder.vin_missing  # type: ignore[attr-defined]

# KAN-813, criterion 5: the workshop status the list shows, sorts and filters is the
# projection's, read through the order's read-only `workshop_status` expression.
_WORKSHOP_STATUS = ServiceOrder.workshop_status  # type: ignore[attr-defined]

_L = "serviceOrders.columns."

SERVICE_ORDER_COLUMNS: Registry = (
    ColumnSpec("orderNumber", ServiceOrder.order_number, "text", _L + "orderNumber", default_visible=True),
    ColumnSpec("vehicleLabel", ServiceOrder.vehicle_label, "text", _L + "vehicle", default_visible=True),
    # KAN-942: the car is named by its plate; its VIN is a column of its own, one click away.
    ColumnSpec("vehicleVin", ServiceOrder.vehicle_vin, "text", _L + "vehicleVin"),
    # The composite «Fahrzeug · Auftraggeber» cell shows the ordering party; its own column is one click away.
    ColumnSpec("contactLabel", ServiceOrder.contact_label, "text", _L + "contact"),
    ColumnSpec(
        "state", ServiceOrder.state, "enum", _L + "state", default_visible=True,
        enum=ServiceOrderState, enum_label_prefix="serviceOrder.state",
    ),
    ColumnSpec(
        "workshopStatus", _WORKSHOP_STATUS, "enum", _L + "workshopStatus", default_visible=True,
        enum=WorkshopStatus, enum_label_prefix="serviceOrder.workshopStatus",
    ),
    # KAN-815: «Kontrolle nicht bestanden» is a mark of the list (section 3.9), shown by default.
    ColumnSpec(
        "qualityCheckFailed", _QUALITY_CHECK_FAILED, "boolean", _L + "qualityCheckFailed", default_visible=True
    ),
    # KAN-862: «VIN fehlt», a mark of the list shown by default and a filter (criterion 2).
    ColumnSpec("vinMissing", _VIN_MISSING, "boolean", _L + "vinMissing", default_visible=True),
    ColumnSpec("orderDate", ServiceOrder.order_date, "date", _L + "orderDate", default_visible=True),
    ColumnSpec("locationLabel", ServiceOrder.location_label, "text", _L + "location", default_visible=True),
    # KAN-866: the responsible advisor, an optional column of D1.
    ColumnSpec("advisorLabel", ServiceOrder.advisor_label, "text", _L + "advisor"),
    ColumnSpec("createdAt", ServiceOrder.created_at, "datetime", _L + "createdAt"),
    # KAN-858 (ADR-060): the order's other facts, one click away, hidden by default.
    ColumnSpec("invoiceRecipientLabel", ServiceOrder.invoice_recipient_label, "text", _L + "invoiceRecipient"),
    ColumnSpec("driverLabel", ServiceOrder.driver_label, "text", _L + "driver"),
    ColumnSpec("dropOffAt", ServiceOrder.drop_off_at, "datetime", _L + "dropOffAt"),
    ColumnSpec("pickUpAt", ServiceOrder.pick_up_at, "datetime", _L + "pickUpAt"),
    ColumnSpec("costCeiling", ServiceOrder.cost_ceiling, "money", _L + "costCeiling"),
    ColumnSpec("readyForBillingAt", ServiceOrder.ready_for_billing_at, "datetime", _L + "readyForBillingAt"),
    ColumnSpec("cancelledAt", ServiceOrder.cancelled_at, "datetime", _L + "cancelledAt"),
    ColumnSpec("cancelReason", ServiceOrder.cancel_reason, "text", _L + "cancelReason"),
    ColumnSpec("updatedAt", ServiceOrder.updated_at, "datetime", _L + "updatedAt"),
)

# KAN-1668: an id is no column a user could read, sort or filter by.
_CONTACT_PARAMETER = "The list narrows to one contact's orders by its parameter `contactId`"

# KAN-858 (ADR-060): each persisted column that is no grid column, with why — as Stock's
# `STOCK_ITEM_EXCLUDED_COLUMNS`. A new column of `ServiceOrder` fails the registry test until
# it is a column or listed here.
SERVICE_ORDER_EXCLUDED_COLUMNS: dict[str, str] = {
    "id": "the row's identity; the list opens the order by it",
    "tenant_id": "the list's scope (rule 7), the same for every row",
    "version": "If-Match bookkeeping, no business fact",
    "location_id": "the location's id; shown by `locationLabel`",
    "location_label_refreshed_at": "label-refresh bookkeeping (the three-column pattern)",
    "contact_id": f"the ordering party's id; shown by `contactLabel`. {_CONTACT_PARAMETER}",
    "contact_label_refreshed_at": "label-refresh bookkeeping (the three-column pattern)",
    "invoice_recipient_contact_id": (
        f"the invoice recipient's id; shown by `invoiceRecipientLabel`. {_CONTACT_PARAMETER}"
    ),
    "invoice_recipient_label_refreshed_at": "label-refresh bookkeeping (the three-column pattern)",
    "driver_contact_id": f"the driver's id; shown by `driverLabel`. {_CONTACT_PARAMETER}",
    "driver_label_refreshed_at": "label-refresh bookkeeping (the three-column pattern)",
    "vehicle_id": "the vehicle record's id; shown by `vehicleLabel`",
    "vehicle_label_refreshed_at": "label-refresh bookkeeping (the three-column pattern)",
    "vehicle_configuration_id": (
        "the configuration's id while the car has no VIN (ADR-242); shown by `vehicleLabel`, its absence of a "
        "record by `vinMissing`"
    ),
    "advisor_user_id": "the advisor's user id; shown by `advisorLabel`",
    "advisor_label_refreshed_at": "label-refresh bookkeeping (the three-column pattern)",
    "drop_off_booking_id": "the planner booking's id; the drop-off time is `dropOffAt`",
    "pick_up_booking_id": "the planner booking's id; the pick-up time is `pickUpAt`",
    "created_by": "a user id with no label column; the order's history names who created it",
    "updated_by": "a user id with no label column; the order's history names who changed it",
    "cancelled_by": "a user id with no label column; the order's history names who cancelled",
    "ready_for_billing_by": "a user id with no label column; the order's history names who confirmed",
    "payment_terms": (
        "only the terms typed on the order; empty means they are read from the invoice recipient or the "
        "business's default (ruling 186), and a Kreditsperre overrides them — a column would show the "
        "override, not the terms in force; the order's billing view shows those"
    ),
}

DEFAULT_SERVICE_ORDER_SORT = (("createdAt", "desc"),)


def service_order_grid_schema() -> GridSchemaRead:
    """The served schema of the order list, as `aftersales.public` hands it to
    the type generator (scripts/generate_openapi_schema.py; ADR-047)."""

    return grid_schema(SERVICE_ORDER_COLUMNS)
