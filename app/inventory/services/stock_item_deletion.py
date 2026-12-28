"""«Löschen» of a pipeline car (KAN-926, FR-I-04; Anto, 11.12.2026; ADR-461).

Rules held here:
- **Only a car the Betrieb never bought and nothing holds** can be deleted: `DeleteBlocker` names each
  reason it cannot, in the order a refusal gives them. The stock read carries the same list
  (`deleteBlockedBy`), from the same function, so the screen says why before the click and never
  disagrees with the refusal. A car that left stock or was ever bought names that one reason and no
  further one: nothing the dealer does makes it deletable.
- **The row stays.** `deleted_at`, `deleted_by` and the name as it stood are the one change, with an
  audit row (`deleted`) and the fact `inventory.stock_item.deleted`, in one transaction. Every read
  leaves the car out through `not_deleted()`; the stock number is never given again; the VIN and the
  configuration are free again; there is no undo.
- **A cost booked on it does not stop a person who was told the amount** (Anto, 27.12.2026, KAN-1727): the
  read names what is booked (`bookedOnDelete`), the DELETE says how many entries its dialog named, and any
  other number refuses as `ledger`. So no amount goes unseen, not one booked while the dialog was open either.
  The lines stay, the audit row keeps the amounts. A consumer names none: a car with a line stays for a person.
- **A deal that names the car does not block it** (Anto, Q2 A): Sales marks its open offers and pending
  contracts on that fact. A signed contract does, through its reservation, and so does the live
  contract a trade-in car came from: the signature promises the Betrieb that car.

Locks: the caller holds the car's row lock (`get_stock_item_for_update_or_404`), as do a reservation, a
purchase booking, its draft, a cost booking and a listing, so each runs before or after the deletion,
never beside it. The one writer of `deleted_*` (a consumer too: `cancelled_trade_in.py`); the CHECK
`ck_stock_item_deleted_is_a_free_pipeline_car` backs it.
"""

import dataclasses
import datetime as dt
import uuid
from collections.abc import Collection

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.core.errors import ConflictError
from app.core.outbox import publish
from app.inventory.models.cancelled_contract import InventoryCancelledContract
from app.inventory.models.stock_item import DeleteBlocker, LifecycleStatus, ReservationState, StockItem
from app.inventory.services.ledger import BookedAmounts, booked_amounts
from app.inventory.services.not_for_listing import actor_label, listed_channels_of
from app.inventory.services.purchase_draft import drafts_for_items
from app.inventory.services.sales_contract import lives_in_outbox, projected_lives
from app.inventory.services.stock_item import pipeline_origin
from app.inventory.services.stock_item_audit import StockItemAuditAction, record_stock_item_audit
from app.inventory.services.stock_item_events import stock_item_event

DELETED_EVENT = "inventory.stock_item.deleted"

_MESSAGES: dict[DeleteBlocker, str] = {
    DeleteBlocker.LEFT_STOCK: "the car has left stock",
    DeleteBlocker.BOUGHT: "the car was bought",
    DeleteBlocker.RESERVED: "the car is reserved",
    DeleteBlocker.CONTRACT_LIVE: "the contract the car came from is not cancelled",
    DeleteBlocker.LISTED: "the car is listed; take it off every listing first",
    DeleteBlocker.LEDGER: "the car has entries in its cost sheet that were not named before the deletion",
    DeleteBlocker.PURCHASE_DRAFT: "a purchase was begun on the car; discard the draft first",
}


def _never_deletable(item: StockItem) -> DeleteBlocker | None:
    """A car that left stock, or was ever bought: a stornoed one keeps its vehicle record."""

    if item.left_stock_at is not None:
        return DeleteBlocker.LEFT_STOCK
    if (
        item.lifecycle_status != LifecycleStatus.PIPELINE
        or item.purchase_price is not None
        or item.vehicle_id is not None
        or item.in_stock_at is not None
    ):
        return DeleteBlocker.BOUGHT
    return None


def _is_reserved(item: StockItem) -> bool:
    return (
        item.reservation_state != ReservationState.NONE
        or item.active_reservation_id is not None
        or item.reserved_by_contract_id is not None
    )


def _origin_contract(item: StockItem) -> uuid.UUID | None:
    contract_id = pipeline_origin(item.pipeline_ref).get("originContractId")
    return uuid.UUID(contract_id) if contract_id else None


def _live_contracts(db: Session, *, tenant_id: uuid.UUID, contract_ids: Collection[uuid.UUID]) -> set[uuid.UUID]:
    """Which of the contracts Stock has not recorded as cancelled in their newest life (KAN-928). A
    cancellation Stock has not consumed yet leaves the contract live: the safe side, and it passes.
    The outbox is read before the projection (`sales_contract.py`, «Read order»)."""

    if not contract_ids:
        return set()
    in_outbox = lives_in_outbox(db, tenant_id=tenant_id, contract_ids=contract_ids)
    projected = projected_lives(db, tenant_id=tenant_id, contract_ids=contract_ids)
    cancelled: dict[uuid.UUID, int] = {
        contract_id: life
        for contract_id, life in db.execute(
            select(InventoryCancelledContract.contract_id, InventoryCancelledContract.reopen_count).where(
                InventoryCancelledContract.tenant_id == tenant_id,
                InventoryCancelledContract.contract_id.in_(contract_ids),
            )
        )
    }
    return {
        contract_id
        for contract_id in contract_ids
        if cancelled.get(contract_id, -1) < max(in_outbox.get(contract_id, 0), projected.get(contract_id, 0))
    }


@dataclasses.dataclass(frozen=True)
class DeletionCheck:
    """`held_by`: what keeps the car whoever asks. `booked`: what is booked on a car never bought, which
    the person who deletes it is told first (None: nothing, or a car no one can delete)."""

    held_by: tuple[DeleteBlocker, ...] = ()
    booked: BookedAmounts | None = None

    def blockers(self, *, entries_named: int = 0) -> list[DeleteBlocker]:
        """Why the car cannot be deleted by somebody who was told of `entries_named` Wagenbuch entries,
        in the order a refusal names them; an empty list when it can."""

        unnamed = self.booked is not None and self.booked.entry_count != entries_named
        found = {*self.held_by, DeleteBlocker.LEDGER} if unnamed else set(self.held_by)
        return [blocker for blocker in DeleteBlocker if blocker in found]


def check_deletion(
    db: Session, items: list[StockItem], *, drafted: Collection[uuid.UUID] | None = None
) -> dict[uuid.UUID, DeletionCheck]:
    """What stands against deleting each car of one Betrieb, by stock item id.
    A bought car is judged by its row alone; the pipeline cars of a page together cost one query per
    fact, however many they are. `drafted`: the cars holding a purchase draft, when the caller has
    read them already (the stock read)."""

    checks: dict[uuid.UUID, DeletionCheck] = {}
    free: list[StockItem] = []
    for item in items:
        never = _never_deletable(item)
        if never is None:
            free.append(item)
        else:
            checks[item.id] = DeletionCheck(held_by=(never,))
    if not free:
        return checks

    tenant_id = free[0].tenant_id
    ids = [item.id for item in free]
    origins = {item.id: _origin_contract(item) for item in free}
    live = _live_contracts(db, tenant_id=tenant_id, contract_ids={c for c in origins.values() if c is not None})
    listed = listed_channels_of(db, tenant_id=tenant_id, stock_item_ids=ids)
    booked = booked_amounts(db, tenant_id=tenant_id, stock_item_ids=ids)
    if drafted is None:
        drafted = drafts_for_items(db, free).keys()
    for item in free:
        held = {
            DeleteBlocker.RESERVED: _is_reserved(item),
            DeleteBlocker.CONTRACT_LIVE: origins[item.id] in live,
            DeleteBlocker.LISTED: item.id in listed,
            DeleteBlocker.PURCHASE_DRAFT: item.id in drafted,
        }
        checks[item.id] = DeletionCheck(
            held_by=tuple(blocker for blocker, holds in held.items() if holds), booked=booked.get(item.id)
        )
    return checks


def _audited_amounts(booked: BookedAmounts | None) -> dict[str, object]:
    """The amounts leave every screen with the car, so its audit row keeps them (KAN-1727)."""

    if booked is None:
        return {}
    return {
        "bookedCosts": str(booked.costs),
        "bookedRevenues": str(booked.revenues),
        "bookedEntries": booked.entry_count,
    }


def stock_item_deleted_at(db: Session, *, tenant_id: uuid.UUID, stock_item_id: uuid.UUID) -> dt.datetime | None:
    """When the Betrieb deleted this car; None for one it did not, and for an unknown id."""

    return db.scalar(
        select(StockItem.deleted_at).where(StockItem.tenant_id == tenant_id, StockItem.id == stock_item_id)
    )


def delete_stock_item(db: Session, *, item: StockItem, actor_id: uuid.UUID, entries_named: int = 0) -> None:
    """The dealer's «Löschen»; `entries_named`: how many Wagenbuch entries its dialog named. The caller
    holds the car's row lock and checked If-Match."""

    delete_and_flush(db, item=item, actor_id=actor_id, entries_named=entries_named)
    db.commit()


def delete_and_flush(
    db: Session, *, item: StockItem, actor_id: uuid.UUID | None, reason: str | None = None, entries_named: int = 0
) -> None:
    """Refuses (409, the first blocker as `reason`, all of them as `reasons`) or deletes; commit-free, for
    a caller whose own transaction it belongs to: a consumer passes no `actor_id` (the system) and, as
    `reason`, the fact it acts on. The caller holds the car's row lock, as a cost booking does."""

    check = check_deletion(db, [item])[item.id]
    blockers = check.blockers(entries_named=entries_named)
    if blockers:
        first = blockers[0]
        details: dict[str, object] = {"reason": first.value, "reasons": [blocker.value for blocker in blockers]}
        if DeleteBlocker.LISTED in blockers:
            details["channels"] = listed_channels_of(db, tenant_id=item.tenant_id, stock_item_ids=[item.id])[item.id]
        raise ConflictError(f"Stock item {item.stock_number} cannot be deleted: {_MESSAGES[first]}.", details=details)

    item.deleted_at = utcnow()
    item.deleted_by = actor_id
    item.deleted_by_label = actor_label(db, actor_id)
    item.updated_by = actor_id
    item.version += 1
    db.flush()
    record_stock_item_audit(
        db,
        item_id=item.id,
        tenant_id=item.tenant_id,
        action=StockItemAuditAction.DELETED,
        actor_id=actor_id,
        before={
            "stockNumber": item.stock_number,
            "vehicleLabel": item.vehicle_label,
            "vin": item.vin,
            "configurationId": str(item.configuration_id) if item.configuration_id else None,
            **_audited_amounts(check.booked),
        },
        after={"deletedAt": item.deleted_at.isoformat()},
        reason=reason,
    )
    publish(
        db,
        stock_item_event(
            item,
            DELETED_EVENT,
            {
                "vehicleLabel": item.vehicle_label,
                "configurationId": str(item.configuration_id) if item.configuration_id else None,
                "deletedAt": item.deleted_at.isoformat(),
                "deletedBy": str(actor_id) if actor_id else None,
            },
        ),
    )
