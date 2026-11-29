"""Aftersales' ownership provider (KAN-200; FR-A-37, D-A-35), with the group
`orders` since KAN-866: the open workshop orders (draft, accepted — table 3.1)
whose responsible advisor the user is.

It follows Sales' provider (`app/sales/services/ownership.py`) rule for rule:

- A user id names one person platform-wide, so the count covers every Betrieb
  the user is the advisor of orders in.
- A hand-over to a colleague moves every such order to them, and is refused as
  a whole when the colleague cannot act in one of those Betriebe (422 with a
  count, never which Betrieb) — the manager then chooses nobody, and that
  Betrieb hands them over from its own queue (D1's chip «Ohne Berater»,
  `chip=unassigned`).
- `to_user_id` None leaves the orders without an advisor.
- Frozen orders (ready for billing, cancelled) keep their advisor: they are
  history, as Sales' signed contracts keep their seller.

`transfer` runs on a session of its own and commits there (ADR-047): an
Aftersales write that platform's status change neither contains nor undoes.
Each order moved gets a new version (an open screen then saves as stale) and an
audit row in its history (`service_order_advisor_handover`) with the reason.
"""

import logging
import uuid
from collections.abc import Callable

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.aftersales.models.service_order import ServiceOrder
from app.aftersales.services.service_order import ENTITY_TYPE, OPEN_STATES
from app.core.audit import record_audit_event
from app.core.base import utcnow
from app.core.errors import UnprocessableEntityError
from app.core.ownership import OwnedGroup, OwnershipRefusal, OwnershipTransfer
from app.platform.public import list_user_dealership_ids

logger = logging.getLogger(__name__)

MODULE = "aftersales"
GROUP_ORDERS = "orders"
COLLEAGUE_CANNOT_ACT_THERE = "colleague_cannot_act_there"
# Table 3.1: an order is open while draft or accepted.
_OPEN = tuple(OPEN_STATES)


def _open_orders(db: Session, *, user_id: uuid.UUID, lock: bool) -> list[ServiceOrder]:
    stmt = (
        select(ServiceOrder)
        .where(ServiceOrder.advisor_user_id == user_id, ServiceOrder.state.in_(_OPEN))
        .order_by(ServiceOrder.id)
    )
    if lock:
        stmt = stmt.with_for_update()
    return list(db.scalars(stmt))


def _colleague_refusal(db: Session, *, to_user_id: uuid.UUID | None, orders: list[ServiceOrder]) -> OwnershipRefusal | None:
    if to_user_id is None:
        return None
    allowed = list_user_dealership_ids(db, user_id=to_user_id)
    elsewhere = sum(1 for order in orders if order.tenant_id not in allowed)
    if not elsewhere:
        return None
    return OwnershipRefusal(
        code=COLLEAGUE_CANNOT_ACT_THERE,
        message=(
            f"aftersales/{GROUP_ORDERS}: {elsewhere} of these orders belong to another business the colleague cannot "
            "act in — leave the group unassigned (null), and that business hands them over from its own queue, or "
            "choose a colleague who is a member there."
        ),
        count=elsewhere,
    )


class AftersalesOwnershipProvider:
    module = MODULE

    def list_open(self, db: Session, *, dealership_id: uuid.UUID, user_id: uuid.UUID) -> list[OwnedGroup]:
        count = db.scalar(
            select(func.count(ServiceOrder.id)).where(
                ServiceOrder.advisor_user_id == user_id, ServiceOrder.state.in_(_OPEN)
            )
        )
        return [OwnedGroup(module=MODULE, group=GROUP_ORDERS, count=int(count))] if count else []

    def refuses(self, db: Session, *, from_user_id: uuid.UUID, transfer: OwnershipTransfer) -> OwnershipRefusal | None:
        if transfer.to_user_id is None or transfer.group != GROUP_ORDERS:
            return None
        return _colleague_refusal(db, to_user_id=transfer.to_user_id, orders=_open_orders(db, user_id=from_user_id, lock=False))

    def transfer(
        self,
        session_factory: Callable[[], Session],
        *,
        dealership_id: uuid.UUID,
        from_user_id: uuid.UUID,
        transfer: OwnershipTransfer,
        actor_id: uuid.UUID | None,
        reason: str | None,
    ) -> int:
        if transfer.group != GROUP_ORDERS:
            raise ValueError(f"aftersales owns no group '{transfer.group}'")
        db = session_factory()
        try:
            moved = _transfer_orders(db, from_user_id=from_user_id, transfer=transfer, actor_id=actor_id, reason=reason)
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
        logger.info(
            "aftersales.ownership.transferred group=%s from=%s to=%s count=%d",
            transfer.group,
            from_user_id,
            transfer.to_user_id,
            moved,
            extra={"group": transfer.group, "fromUserId": str(from_user_id), "count": moved},
        )
        return moved


def _transfer_orders(
    db: Session, *, from_user_id: uuid.UUID, transfer: OwnershipTransfer, actor_id: uuid.UUID | None, reason: str | None
) -> int:
    orders = _open_orders(db, user_id=from_user_id, lock=True)
    refusal = _colleague_refusal(db, to_user_id=transfer.to_user_id, orders=orders)
    if refusal is not None:
        raise UnprocessableEntityError(
            refusal.message,
            details={
                "module": MODULE,
                "group": GROUP_ORDERS,
                "toUserId": str(transfer.to_user_id),
                "reason": refusal.code,
                "count": refusal.count,
            },
        )
    now = utcnow()
    label = (transfer.to_label or "")[:200] if transfer.to_user_id is not None else None
    for order in orders:
        before = {"advisorUserId": str(order.advisor_user_id), "advisorLabel": order.advisor_label}
        order.advisor_user_id = transfer.to_user_id
        order.advisor_label = label
        order.advisor_label_refreshed_at = now if transfer.to_user_id is not None else None
        order.version += 1
        order.updated_by = actor_id
        order.updated_at = now
        record_audit_event(
            db,
            entity_type=ENTITY_TYPE,
            entity_id=order.id,
            tenant_id=order.tenant_id,
            action="service_order_advisor_handover",
            actor_id=actor_id,
            before=before,
            after={
                "advisorUserId": str(transfer.to_user_id) if transfer.to_user_id else None,
                "advisorLabel": label,
            },
            reason=reason,
        )
    db.flush()
    return len(orders)
