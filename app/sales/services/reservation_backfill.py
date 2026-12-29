"""Pending contracts from before KAN-1588 ask for their stock car (ADR-420 (8)).

Until KAN-1588 only the confirmation reserved. Every pending contract with a stock car and no
reservation asks for one here, the oldest first, so of two contracts on one car the older gets it.
Each contract is a unit of its own: locked, asked for on a session of its own
(`contract_reservation.take`, ADR-047), then committed with `sales.contract.vehicle_changed`, from
which Stock's projection learns which car the contract names. No version bump: an open screen stays
valid. A second run finds only the contracts refused before, asks again and changes nothing; one cut
off between the two commits finds the reservation Stock made and takes it.
"""

import logging
import uuid
from collections import Counter
from collections.abc import Callable

from sqlalchemy import ColumnElement, select
from sqlalchemy.orm import Session

from app.core.correlation import correlation_scope
from app.core.errors import ConflictError
from app.core.outbox import OutboxEvent, publish
from app.sales.models.contract import ContractStatus, SalesContract
from app.sales.services import contract_reservation
from app.sales.services.contract_events import vehicle_changed_payload

logger = logging.getLogger(__name__)

RESERVED = "reserved"
FAILED = "failed"
# Stock's reasons, as it states them: the car is another contract's, gone, or deleted.
REFUSALS = ("vehicle_reserved", "vehicle_left_stock", "vehicle_removed_from_stock")


def unreserved_clause() -> ColumnElement[bool]:
    """An open contract that names a stock car and holds none. Reconciliation reports them too."""

    return (
        SalesContract.status.in_((ContractStatus.PENDING, ContractStatus.CONFIRMED))
        & (SalesContract.vehicle_source == "stock")
        & SalesContract.stock_item_id.is_not(None)
        & SalesContract.reservation_id.is_(None)
        & SalesContract.legacy_transaction_id.is_(None)
    )


def _pending_clause() -> ColumnElement[bool]:
    return unreserved_clause() & (SalesContract.status == ContractStatus.PENDING)


def waiting(db: Session) -> list[uuid.UUID]:
    return list(
        db.scalars(select(SalesContract.id).where(_pending_clause()).order_by(SalesContract.created_at, SalesContract.id))
    )


def reserve_waiting(session_factory: Callable[[], Session]) -> Counter[str]:
    """How many contracts ended how: `reserved`, one of `REFUSALS`, or `failed` (logged)."""

    db = session_factory()
    try:
        ids = waiting(db)
        db.rollback()
        counts: Counter[str] = Counter()
        with correlation_scope():  # one run, one correlation id on every fact
            for contract_id in ids:
                try:
                    outcome = _reserve_one(db, contract_id, session_factory)
                except Exception:
                    logger.exception("contract_reservation_backfill_failed", extra={"contractId": str(contract_id)})
                    outcome = FAILED
                db.rollback()
                if outcome is not None:
                    counts[outcome] += 1
        return counts
    finally:
        db.close()


def _reserve_one(db: Session, contract_id: uuid.UUID, session_factory: Callable[[], Session]) -> str | None:
    contract = db.scalar(select(SalesContract).where(SalesContract.id == contract_id, _pending_clause()).with_for_update())
    if contract is None:
        return None  # confirmed, cancelled or edited since the list was read
    try:
        contract_reservation.take(session_factory, contract=contract)
    except ConflictError as refusal:
        reason = str((refusal.details or {}).get("reason"))
        if reason not in REFUSALS:
            raise
        return reason
    publish(
        db,
        OutboxEvent(
            event_type="sales.contract.vehicle_changed",
            tenant_id=contract.tenant_id,
            producer="sales",
            aggregate_type="sales_contract",
            aggregate_id=contract.id,
            payload=vehicle_changed_payload(
                contract, previous=None, current=contract_reservation.held_car(contract)
            ),
        ),
    )
    db.commit()
    return RESERVED
