"""The workshop order list's column registry (KAN-848; ADR-179, FR-UI-01,
`.claude/rules/ui-grid.md`: every column sortable server-side). Each field the
order list shows sorts and filters through `app.core.list_query`; the grid
reads which ones sort from `GET /v1/service-orders/grid-schema`.

The registry holds the fields `ServiceOrderSummary` carries. Word columns sort
under `nexotec_text_sort` (ADR-190, applied by `SortField`); the order number
is an identifier (`IDENTIFIER_TEXT` on its column) and keeps byte order.
"""

from app.aftersales.models.service_order import ServiceOrder, ServiceOrderState
from app.aftersales.models.service_stay import WorkshopStatus
from app.core.list_query import ColumnSpec, GridSchemaRead, Registry, grid_schema

# KAN-815, KAN-891: «Kontrolle nicht bestanden» — a fail still open, read from the workshop-status projection.
_QUALITY_CHECK_FAILED = ServiceOrder.quality_check_failed  # type: ignore[attr-defined]

# KAN-813, criterion 5: the workshop status the list shows, sorts and filters is the
# projection's, read through the order's read-only `workshop_status` expression.
_WORKSHOP_STATUS = ServiceOrder.workshop_status  # type: ignore[attr-defined]

_L = "serviceOrders.columns."

SERVICE_ORDER_COLUMNS: Registry = (
    ColumnSpec("orderNumber", ServiceOrder.order_number, "text", _L + "orderNumber", default_visible=True),
    ColumnSpec("vehicleLabel", ServiceOrder.vehicle_label, "text", _L + "vehicle", default_visible=True),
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
    ColumnSpec("orderDate", ServiceOrder.order_date, "date", _L + "orderDate", default_visible=True),
    ColumnSpec("locationLabel", ServiceOrder.location_label, "text", _L + "location", default_visible=True),
    # KAN-866: the responsible advisor, an optional column of D1.
    ColumnSpec("advisorLabel", ServiceOrder.advisor_label, "text", _L + "advisor"),
    ColumnSpec("createdAt", ServiceOrder.created_at, "datetime", _L + "createdAt"),
)

DEFAULT_SERVICE_ORDER_SORT = (("createdAt", "desc"),)


def service_order_grid_schema() -> GridSchemaRead:
    """The served schema of the order list, as `aftersales.public` hands it to
    the type generator (scripts/generate_openapi_schema.py; ADR-047)."""

    return grid_schema(SERVICE_ORDER_COLUMNS)
