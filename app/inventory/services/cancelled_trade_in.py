"""What becomes of a cancelled contract's trade-in car (KAN-1694; FR-I-02b; Anto, 11.12.2026, KAN-929
question 4: «the unbooked trade-in item is deleted, not kept flagged»).

A signed contract cannot be reopened (ADR-347), so the car its confirmation took in never comes. Stock
acts on the `sales.contract.cancelled` it already consumes, in the transaction that records the
cancellation, under the contract's lock:

- the car nobody bought and nothing holds is deleted as «Löschen» deletes one (`stock_item_deletion`,
  the one rule and the one writer), by the system, its audit row naming the cancellation;
- any other stays as it is: bought, stornoed, reserved, listed (decided 27.12.2026: it is deleted by hand
  once its adverts are withdrawn), with a cost or a purchase begun (a person deletes the first once told
  the amount, KAN-1727, the second once the draft is discarded). Its «Verlauf» says that the contract
  was cancelled and what keeps the car, and `inventory.stock_item.origin_contract_cancelled` states the
  same: the data-quality fact FR-I-02b asks for.

Only the consumer settles a car, and only as it records the cancellation: a second delivery finds it
settled, and the backfill of older cancellations (`reservation_backfill`) deletes no car.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.outbox import publish
from app.inventory.models.stock_item import StockItem, not_deleted
from app.inventory.services.sales_contract import CANCELLED
from app.inventory.services.stock_item import trade_in_ref
from app.inventory.services.stock_item_audit import StockItemAuditAction, record_stock_item_audit
from app.inventory.services.stock_item_deletion import check_deletion, delete_and_flush
from app.inventory.services.stock_item_events import stock_item_event

ORIGIN_CONTRACT_CANCELLED_EVENT = "inventory.stock_item.origin_contract_cancelled"


def settle_trade_in_of_cancelled_contract(
    db: Session, *, tenant_id: uuid.UUID, contract_id: uuid.UUID, contract_number: str
) -> None:
    """Commit-free (the consumer harness commits). The caller holds the contract's lock and has just
    recorded its cancellation; a contract without a trade-in, or whose car is deleted, changes nothing."""

    item = db.scalar(
        select(StockItem)
        .where(StockItem.tenant_id == tenant_id, StockItem.pipeline_ref == trade_in_ref(contract_id), not_deleted())
        .with_for_update(key_share=True)
    )
    if item is None:
        return
    reason = f"{CANCELLED} {contract_number}"
    blockers = [blocker.value for blocker in check_deletion(db, [item])[item.id].blockers()]
    if not blockers:
        delete_and_flush(db, item=item, actor_id=None, reason=reason)
        return
    record_stock_item_audit(
        db,
        item_id=item.id,
        tenant_id=tenant_id,
        action=StockItemAuditAction.ORIGIN_CONTRACT_CANCELLED,
        actor_id=None,
        after={"contractNumber": contract_number, "keptBecause": blockers},
        reason=reason,
    )
    publish(
        db,
        stock_item_event(
            item,
            ORIGIN_CONTRACT_CANCELLED_EVENT,
            {"contractId": str(contract_id), "contractNumber": contract_number, "keptBecause": blockers},
        ),
    )
