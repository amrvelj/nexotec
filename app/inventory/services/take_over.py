"""The take-over facts of a bought car, changed later (KAN-1265 PR 12; Anto, 25.12.2026, ruling dd):
«Anzahl Schlüssel», «Reifen dabei» and «Zustand bei der Übernahme», which the booking records
(`purchase.record_purchase`) and shows in the car page's «Einkauf» card — a key lost, the tyres
swapped. The km is not one of them: it stays the car's inline edit.

Rules held here:
- **Only a bought car** (409 `take_over_needs_purchase`): before the booking there is nothing to
  change, and the booking itself records them.
- A field left out is kept; `tyres` and the condition clear with an explicit null (a blank condition
  too); the keys cannot (the schema's 422).
- **Audited on the car, in the same transaction**, one row per changed field with before and after
  (`key_count_changed`, `tyres_changed`, `take_over_condition_changed`) — its «Verlauf». A save that
  changes nothing steps no version and writes no row (the order's precedent).
- No outbox event: internal facts, no other context reads them (ruling dd: no listing, no customer
  document).
"""

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.core.errors import ConflictError
from app.inventory.models.stock_item import StockItem
from app.inventory.schemas.stock_item import StockItemTakeOverUpdate
from app.inventory.services.purchase import blank_is_none
from app.inventory.services.stock_item_audit import StockItemAuditAction, record_stock_item_audit


def record_take_over(
    db: Session, *, item: StockItem, data: StockItemTakeOverUpdate, actor_id: uuid.UUID | None
) -> StockItem:
    """The caller took the item's row lock and checked If-Match."""

    if item.purchase_price is None:
        raise ConflictError(
            f"The purchase of stock item {item.stock_number} is not booked — the booking records its take-over.",
            details={"reason": "take_over_needs_purchase", "stockItemId": str(item.id)},
        )
    sent = data.model_fields_set
    changes: list[tuple[StockItemAuditAction, str, Any, Any]] = []
    if "key_count" in sent and data.key_count != item.key_count:
        changes.append((StockItemAuditAction.KEY_COUNT_CHANGED, "keyCount", item.key_count, data.key_count))
        item.key_count = data.key_count
    if "tyres" in sent and data.tyres != item.tyres:
        changes.append(
            (
                StockItemAuditAction.TYRES_CHANGED,
                "tyres",
                item.tyres.value if item.tyres else None,
                data.tyres.value if data.tyres else None,
            )
        )
        item.tyres = data.tyres
    condition = blank_is_none(data.take_over_condition)
    if "take_over_condition" in sent and condition != item.take_over_condition:
        changes.append(
            (StockItemAuditAction.TAKE_OVER_CONDITION_CHANGED, "takeOverCondition", item.take_over_condition, condition)
        )
        item.take_over_condition = condition
    if not changes:
        return item

    item.updated_by = actor_id
    item.version += 1
    db.flush()
    for action, field, before, after in changes:
        record_stock_item_audit(
            db,
            item_id=item.id,
            tenant_id=item.tenant_id,
            action=action,
            actor_id=actor_id,
            before={field: before},
            after={field: after},
        )
    db.commit()
    db.refresh(item)
    return item
