"""FR-I-21 «Zustand ändern» (PRD-Stock K-11; KAN-926): a stock item's
condition changes along K-11's path only, with a reason, audited, and
published as `inventory.stock_item.condition_changed` in the same
transaction (rule 4). Split out of `services/stock_item.py` (KAN-617's size
ratchet) along this seam; the PATCH no longer changes a condition."""

import uuid

from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.errors import UnprocessableEntityError
from app.core.outbox import OutboxEvent, publish
from app.inventory.models.stock_item import (
    CONDITION_CHANGES,
    StockItem,
    StockItemCondition,
    condition_change_targets,
)
from app.inventory.services import website_listing

_EVENT_PRODUCER = "inventory"


def change_condition(
    db: Session, *, item: StockItem, condition: StockItemCondition, reason: str, actor_id: uuid.UUID | None
) -> StockItem:
    """FR-I-21 «Zustand ändern» (KAN-926): along K-11's path only — 422
    `condition_unchanged` for the condition the car has, 422
    `condition_change_not_allowed` (with the `allowed` targets) for any other
    change outside it, before anything is written. Audited `condition_changed`
    with the reason (the previous condition kept in the row's `before`),
    `inventory.stock_item.condition_changed` published in the same transaction
    (rule 4). No VAT event (K-14). The caller holds the row lock and checked
    If-Match."""

    previous = item.condition
    if condition == previous:
        raise UnprocessableEntityError(
            "The car already has this condition.", details={"reason": "condition_unchanged", "field": "condition"}
        )
    if condition not in CONDITION_CHANGES[previous]:
        raise UnprocessableEntityError(
            f"A {previous.value} car does not change to {condition.value} (PRD-Stock K-11).",
            details={
                "reason": "condition_change_not_allowed",
                "field": "condition",
                "allowed": [c.value for c in condition_change_targets(previous)],
            },
        )
    item.condition = condition
    item.updated_by = actor_id
    item.version += 1
    db.flush()
    record_audit_event(
        db,
        entity_type="stock_item",
        entity_id=item.id,
        tenant_id=item.tenant_id,
        action="condition_changed",
        actor_id=actor_id,
        before={"condition": previous.value},
        after={"condition": condition.value},
        reason=reason,
    )
    _publish_condition_changed(db, item=item, previous=previous)
    website_listing.restate_if_listed(db, item)
    db.commit()
    db.refresh(item)
    return item


def _publish_condition_changed(db: Session, *, item: StockItem, previous: StockItemCondition) -> None:
    """The one writer of `inventory.stock_item.condition_changed` (FR-I-21
    rule 5: the old and the new condition)."""

    publish(
        db,
        OutboxEvent(
            event_type="inventory.stock_item.condition_changed",
            tenant_id=item.tenant_id,
            producer=_EVENT_PRODUCER,
            aggregate_type="stock_item",
            aggregate_id=item.id,
            payload={"previousCondition": previous.value, "condition": item.condition.value},
        ),
    )
