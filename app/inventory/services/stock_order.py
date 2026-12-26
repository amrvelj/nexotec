"""«Bestellung erfassen» (KAN-1265 PR 9a; Anto, 24.12.2026: the dealer enters it, on every car not
yet bought). Stock owns the order of a car it has not bought: whom it was ordered from
(`ordered_from_*`, the three-column pattern), when (`order_date`) and the delivery date
(`expected_delivery`; the screens show its calendar week).

Rules held here:
- **Only a car not yet bought, and never a trade-in** (the server's twin of the SPA's `tradeIn.ts`):
  409 `order_purchase_booked` once the purchase is booked (or the car is no longer in the pipeline),
  409 `order_trade_in` for a car a contract took in as a trade-in — by its `pipeline_ref`, or by the
  VIN its contract holds (`trade_in_vin`). Both before anything is read or written.
- **The supplier is a contact of the group, not merged** — the booking's 422s
  (`supplier_contact.supplier_contact_or_422`) — but needs no supplier role: a dealer orders from an
  importer, a brand or another dealer as they are. Judged only when the id changes, so a save of
  the other fields never trips over a contact merged since.
- A field left out is kept, an explicit null clears it. No date is checked against another (Anto).
- **Audited on the car, in the same transaction**: the save that fills the first field of an empty
  order is one `order_recorded` row with all of it; every later save one row per changed field
  (`order_supplier_changed`, `order_date_changed`, `order_delivery_changed`), each with before and
  after. A save that changes nothing steps no version and writes no row (the `not_for_listing`
  precedent).
- No outbox event: no other context reads the order.
"""

import datetime as dt
import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.core.errors import ConflictError
from app.inventory.models.stock_item import LifecycleStatus, StockItem
from app.inventory.schemas.stock_item import StockItemOrderUpdate
from app.inventory.services.stock_item import pipeline_origin
from app.inventory.services.stock_item_audit import StockItemAuditAction, record_stock_item_audit
from app.inventory.services.supplier_contact import supplier_contact_or_422
from app.inventory.services.supplier_lock import lock_supplier_contact
from app.platform.public import get_dealership_or_404


def _refuse_unless_orderable(item: StockItem) -> None:
    if item.purchase_price is not None or item.lifecycle_status != LifecycleStatus.PIPELINE:
        raise ConflictError(
            f"The purchase of stock item {item.stock_number} is booked — its order can no longer be changed.",
            details={"reason": "order_purchase_booked", "stockItemId": str(item.id)},
        )
    if pipeline_origin(item.pipeline_ref).get("originRole") == "trade_in" or item.trade_in_vin is not None:
        raise ConflictError(
            f"Stock item {item.stock_number} is a trade-in — it was not ordered.",
            details={"reason": "order_trade_in", "stockItemId": str(item.id)},
        )


def _day(value: dt.date | None) -> str | None:
    return value.isoformat() if value is not None else None


def _supplier(item: StockItem) -> dict[str, Any]:
    # The id only — stricter than the booking's row, which keeps `supplierLabel` too (unread by the
    # Verlauf): the Verlauf names the contact as Contact names it now (Anto, 23.12.2026: an erasure
    # there removes it here), so an order's row keeps no copy of the name.
    return {"orderedFromContactId": str(item.ordered_from_contact_id) if item.ordered_from_contact_id else None}


def record_order(db: Session, *, item: StockItem, data: StockItemOrderUpdate, actor_id: uuid.UUID | None) -> StockItem:
    """The caller took the supplier lock, then the item's row lock, and checked If-Match."""

    _refuse_unless_orderable(item)
    sent = data.model_fields_set
    supplier_changed = "ordered_from_contact_id" in sent and data.ordered_from_contact_id != item.ordered_from_contact_id
    date_changed = "order_date" in sent and data.order_date != item.order_date
    delivery_changed = "expected_delivery" in sent and data.expected_delivery != item.expected_delivery
    if not (supplier_changed or date_changed or delivery_changed):
        return item

    label: str | None = None
    if supplier_changed and data.ordered_from_contact_id is not None:
        # Re-entrant: the route took it before the item's row lock (supplier_lock.py).
        lock_supplier_contact(db, data.ordered_from_contact_id)
        label = supplier_contact_or_422(
            db,
            dealership=get_dealership_or_404(db, item.tenant_id),
            contact_id=data.ordered_from_contact_id,
            role_required=False,
            field="orderedFromContactId",
        ).label

    first = item.ordered_from_contact_id is None and item.order_date is None and item.expected_delivery is None
    before_supplier, before_date, before_delivery = _supplier(item), item.order_date, item.expected_delivery
    if supplier_changed:
        item.ordered_from_contact_id = data.ordered_from_contact_id
        item.ordered_from_label = label
        item.ordered_from_label_refreshed_at = utcnow() if label is not None else None
    if date_changed:
        item.order_date = data.order_date
    if delivery_changed:
        item.expected_delivery = data.expected_delivery
    item.updated_by = actor_id
    item.version += 1
    db.flush()

    def audit(action: StockItemAuditAction, before: dict[str, Any] | None, after: dict[str, Any]) -> None:
        record_stock_item_audit(
            db, item_id=item.id, tenant_id=item.tenant_id, action=action, actor_id=actor_id, before=before, after=after
        )

    if first:
        audit(
            StockItemAuditAction.ORDER_RECORDED,
            None,
            {**_supplier(item), "orderDate": _day(item.order_date), "expectedDelivery": _day(item.expected_delivery)},
        )
    else:
        if supplier_changed:
            audit(StockItemAuditAction.ORDER_SUPPLIER_CHANGED, before_supplier, _supplier(item))
        if date_changed:
            audit(StockItemAuditAction.ORDER_DATE_CHANGED, {"orderDate": _day(before_date)}, {"orderDate": _day(item.order_date)})
        if delivery_changed:
            audit(
                StockItemAuditAction.ORDER_DELIVERY_CHANGED,
                {"expectedDelivery": _day(before_delivery)},
                {"expectedDelivery": _day(item.expected_delivery)},
            )
    db.commit()
    db.refresh(item)
    return item
