"""The facts a part bought for an order states (KAN-1006 PR-1; ADR-273 (4), ADR-277, ADR-202,
ADR-356 (4), (4a)), in the transaction of the movement (rule 4).

- For Aftersales: `parts.purchase_share.arrived`, `.arrival_taken_back`, `.expected_date_changed`
  — one shape: the share as it stands, with its rising `shareVersion`, and what changed.
- For Finance: `parts.goods.received`, `parts.goods.receipt_taken_back` — one movement of goods
  and value each, per place the pieces went to; from the list «Teile ohne Auftrag» (KAN-1006 PR-2)
  `parts.goods.written_off` and `parts.goods.assigned_to_order` (`without_order.py`), and
  `parts.purchase_share.taken_from_list` for Aftersales.

Decimals leave as plain decimal strings at their stored scale (ADR-261): `qty`, `price`, `money`.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy.orm import Session

from app.core.outbox import OutboxEvent, publish
from app.parts.models.article import Article
from app.parts.models.article_location import PartsLocation
from app.parts.models.purchase import VALUE_SCALE, PurchaseMovement, PurchaseOrder, PurchaseOrderLine
from app.parts.models.supplier import Supplier
from app.parts.services.purchase_values import Share

ARRIVED_EVENT = "parts.purchase_share.arrived"
ARRIVAL_TAKEN_BACK_EVENT = "parts.purchase_share.arrival_taken_back"
EXPECTED_DATE_CHANGED_EVENT = "parts.purchase_share.expected_date_changed"
GOODS_RECEIVED_EVENT = "parts.goods.received"
GOODS_RECEIPT_TAKEN_BACK_EVENT = "parts.goods.receipt_taken_back"
_PRODUCER = "parts"
_SHARE_AGGREGATE = "purchase_share"
_MOVEMENT_AGGREGATE = "purchase_movement"


def text(value: Decimal | dt.date | uuid.UUID | None) -> str | None:
    if value is None:
        return None
    return value.isoformat() if isinstance(value, dt.date) else str(value)


def fixed(value: Decimal | None, places: int) -> str | None:
    """A decimal as a plain decimal string at the stored scale (ADR-261: «4» and «4.000» are one
    quantity, and no exponent goes on the wire); a value that cannot be one is passed as written,
    for the field rules to refuse."""

    if value is None:
        return None
    try:
        at_scale = value.quantize(Decimal(1).scaleb(-places))
    except InvalidOperation:
        return str(value)
    # More decimals than the scale keeps is no spelling of a stored value: passed as written, so
    # a key reused with it is refused as another call, never replayed as the rounded one.
    return format(at_scale, "f") if at_scale == value else str(value)


def qty(value: Decimal | None) -> str | None:
    return fixed(value, 3)


def price(value: Decimal | None) -> str | None:
    return fixed(value, 4)


def money(value: Decimal | None) -> str | None:
    return fixed(value, VALUE_SCALE)


# --- facts ------------------------------------------------------------------------------------


def share_payload(view: Share, *, change: dict[str, Any]) -> dict[str, Any]:
    return {
        "shareId": str(view.share_id),
        "purposeReference": str(view.purpose_reference),
        "orderNumber": view.order_number,
        "purchaseOrderId": str(view.purchase_order_id),
        "purchaseOrderNumber": view.purchase_order_number,
        "purchaseOrderLineId": str(view.purchase_order_line_id),
        "articleId": str(view.article_id),
        "supplierContactId": str(view.supplier_contact_id),
        "shareVersion": view.version,
        "quantityOrdered": qty(view.quantity_ordered),
        "quantityArrived": qty(view.quantity_arrived),
        "valueArrived": money(view.value_arrived),
        "quantityCostUnknown": qty(view.quantity_cost_unknown),
        "expectedDate": view.expected_date.isoformat(),
        "state": view.state.value,
        "change": change,
    }


def publish_share(
    db: Session, *, event_type: str, dealership_id: uuid.UUID, view: Share, change: dict[str, Any]
) -> None:
    publish(
        db,
        OutboxEvent(
            event_type=event_type,
            tenant_id=dealership_id,
            producer=_PRODUCER,
            aggregate_type=_SHARE_AGGREGATE,
            aggregate_id=view.share_id,
            payload=share_payload(view, change=change),
        ),
    )


def publish_goods(
    db: Session,
    *,
    event_type: str,
    movement: PurchaseMovement,
    line: PurchaseOrderLine,
    order: PurchaseOrder,
    article: Article,
    quantity: Decimal,
    order_number: str | None,
    purpose_reference: uuid.UUID | None,
    document_number: str | None = None,
    part_without_order_id: uuid.UUID | None = None,
    write_off_reason: str | None = None,
    write_off_reason_id: uuid.UUID | None = None,
) -> None:
    """ADR-277: one movement of goods and value, for Finance — one shape for every `parts.goods.*`
    fact (ADR-202): what does not apply is null. The document number is the purchase order's
    unless the movement has its own (a write-off's, check 206); the list's row names where pieces
    came off «Teile ohne Auftrag», and a write-off carries its reason."""

    location = db.get(PartsLocation, order.parts_location_id)
    supplier = db.get(Supplier, order.supplier_id)
    assert location is not None and supplier is not None
    value = None if movement.unit_value is None else quantity * movement.unit_value
    publish(
        db,
        OutboxEvent(
            event_type=event_type,
            tenant_id=movement.tenant_id,
            producer=_PRODUCER,
            aggregate_type=_MOVEMENT_AGGREGATE,
            aggregate_id=movement.id,
            payload={
                "movementId": str(movement.id),
                "locationId": str(location.location_id),
                "articleId": str(article.id),
                "articleGroupId": str(article.article_group_id),
                "quantity": qty(quantity),
                "unitValue": price(movement.unit_value),
                "value": money(value),
                "documentNumber": document_number or order.number,
                "purchaseOrderLineId": str(line.id),
                "supplierContactId": str(supplier.contact_id),
                "forOrder": order_number is not None,
                "orderNumber": order_number,
                "purposeReference": text(purpose_reference),
                "recordedAt": movement.recorded_at.isoformat(),
                "partWithoutOrderId": text(part_without_order_id),
                "writeOffReason": write_off_reason,
                "writeOffReasonId": text(write_off_reason_id),
            },
        ),
    )
