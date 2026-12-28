"""The Wagenbuch command surface (WP-7 PR-6). "Building this now is what
stops aftersales writing into Stock's tables later — five of the eleven
Wagenbuch cost categories originate in contexts that do not exist yet."
recordCost is exposed for two callers today: this PR's own manual-
booking-by-hand UI path (FR-I-15a), and — once WP-8/9/10/11 exist — every
future context that needs to post a cost or revenue against a vehicle,
never given direct table access.
"""

import dataclasses
import datetime as dt
import uuid
from collections.abc import Collection
from decimal import Decimal

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import UnprocessableEntityError
from app.core.outbox import publish
from app.core.uuid7 import uuid7
from app.inventory.models.stock_item import StockItem
from app.inventory.models.stock_item_ledger import (
    AUTOMATIC_ONLY_CATEGORIES,
    DIRECTION_BY_CATEGORY,
    LedgerCategory,
    LedgerDirection,
    StockItemLedger,
)
from app.inventory.services.stock_item_events import stock_item_event

COST_CHANGED_EVENT = "inventory.stock_item.cost_changed"

# KAN-146: the source_refs the purchase booking and its storno write. A hand
# booking may not use them (record_cost refuses), so the reversal's key —
# `storno:` + the reversed entry's id — can never be taken first by hand.
PURCHASE_SOURCE_REF_PREFIX = "purchase:"
STORNO_SOURCE_REF_PREFIX = "storno:"
_RESERVED_SOURCE_REF_PREFIXES = (PURCHASE_SOURCE_REF_PREFIX, STORNO_SOURCE_REF_PREFIX)


def is_period_closed(tenant_id: uuid.UUID, occurred_at: dt.datetime) -> bool:
    """Stubbed — no app.finance/closed-accounting-period concept exists
    yet. Always False until WP-8+ wires a real one; recordCost already
    calls through this function so that wiring is a one-line change, not
    a new call site to find.
    """

    return False


def record_cost(
    db: Session,
    *,
    item: StockItem,
    category: LedgerCategory,
    amount: Decimal,
    occurred_at: dt.datetime,
    source_ref: str,
    actor_id: uuid.UUID | None,
    is_auto: bool = False,
) -> StockItemLedger:
    """Idempotent by (tenant_id, source_ref) — a duplicate submit (the same
    client-generated key resent) returns the EXISTING row, never a 422 and
    never a second entry.

    A `landed_cost` is part of what the car cost (`services/margin.py`), so its
    booking states `inventory.stock_item.cost_changed` in the same transaction
    (KAN-1067, ADR-434): the car and no amount, a private figure (ADR-029);
    a consumer re-reads the cost. Stated for a car not bought yet too — the
    purchase may be booked beside it, and a reader of the cost sees none. The
    purchase and its storno state their own facts.
    """

    # Before the replay lookup: a hand booking naming a purchase or storno key
    # would otherwise be answered with that automatic entry.
    if not is_auto and source_ref.startswith(_RESERVED_SOURCE_REF_PREFIXES):
        raise UnprocessableEntityError(
            "This sourceRef is reserved for the purchase booking and its storno.",
            details={"reason": "source_ref_reserved", "field": "sourceRef"},
        )
    existing = db.scalar(
        select(StockItemLedger).where(
            StockItemLedger.tenant_id == item.tenant_id, StockItemLedger.source_ref == source_ref
        )
    )
    if existing is not None:
        return existing

    if category in AUTOMATIC_ONLY_CATEGORIES and not is_auto:
        raise UnprocessableEntityError(
            f"'{category.value}' may only be booked automatically, never by hand.",
            details={"reason": "category_automatic_only", "category": category.value},
        )
    entry = _add_entry(
        db,
        item=item,
        category=category,
        amount=amount,
        occurred_at=occurred_at,
        source_ref=source_ref,
        actor_id=actor_id,
        is_auto=is_auto,
    )
    if category == LedgerCategory.LANDED_COST:
        publish(db, stock_item_event(item, COST_CHANGED_EVENT, {}))
    db.commit()
    db.refresh(entry)
    return entry


def _add_entry(
    db: Session,
    *,
    item: StockItem,
    category: LedgerCategory,
    amount: Decimal,
    occurred_at: dt.datetime,
    source_ref: str,
    actor_id: uuid.UUID | None,
    is_auto: bool,
) -> StockItemLedger:
    """The one writer of a Wagenbuch row: the closed-book and closed-period
    refusals, then the append. Flushes only — record_cost commits its own;
    the purchase booking and its storno commit with the item (KAN-146)."""

    if item.left_stock_at is not None:
        raise UnprocessableEntityError(
            "This stock item has been sold — its Wagenbuch is closed to new entries.",
            details={"reason": "wagenbuch_closed", "stockItemId": str(item.id)},
        )
    if is_period_closed(item.tenant_id, occurred_at):
        raise UnprocessableEntityError(
            "The accounting period for this date is closed.",
            details={"reason": "accounting_period_closed", "occurredAt": str(occurred_at)},
        )

    entry = StockItemLedger(
        tenant_id=item.tenant_id,
        stock_item_id=item.id,
        category=category,
        direction=DIRECTION_BY_CATEGORY[category],
        amount=amount,
        occurred_at=occurred_at,
        source_ref=source_ref,
        is_auto=is_auto,
        created_by=actor_id,
    )
    db.add(entry)
    db.flush()
    return entry


def post_purchase_entries(
    db: Session,
    *,
    item: StockItem,
    occurred_at: dt.datetime,
    actor_id: uuid.UUID | None,
    additional_costs: Decimal | None = None,
) -> list[StockItemLedger]:
    """KAN-146 (FR-I-15a: the Einstandspreis is an automatic position): the
    purchase booking posts the purchase price as `einstandspreis`, tagged
    automatic, in the booking's own transaction. One key per entry
    (`purchase:<uuid7>`), so a car bought, stornoed and bought again has one
    entry per booking and its storno reverses exactly the ones it undoes.

    KAN-920 (Anto, 2026-12-03, Q2 = B; ADR-254): the dialog's «Nebenkosten»
    (Zoll, Transport, …) are posted with it as one `landed_cost` line, tagged
    automatic like the Einstandspreis, so its storno reverses it too. Every
    other `landed_cost` line stays hand-bookable (FR-I-15a). Together they
    are the margin's cost basis (`services/margin.py`); there is no
    landed-cost figure on the stock item any more."""

    if item.purchase_price is None:
        return []
    entries = [
        _add_entry(
            db,
            item=item,
            category=LedgerCategory.EINSTANDSPREIS,
            amount=item.purchase_price,
            occurred_at=occurred_at,
            source_ref=f"{PURCHASE_SOURCE_REF_PREFIX}{uuid7()}",
            actor_id=actor_id,
            is_auto=True,
        )
    ]
    if additional_costs is not None and additional_costs > 0:
        entries.append(
            _add_entry(
                db,
                item=item,
                category=LedgerCategory.LANDED_COST,
                amount=additional_costs,
                occurred_at=occurred_at,
                source_ref=f"{PURCHASE_SOURCE_REF_PREFIX}{uuid7()}",
                actor_id=actor_id,
                is_auto=True,
            )
        )
    return entries


@dataclasses.dataclass(frozen=True)
class BookedAmounts:
    """What is booked on one car (KAN-1727): a line and its counter-entry cancel out in the sums and
    count as two entries. Lines are only ever added, so the count tells one state of the book from the next."""

    costs: Decimal
    revenues: Decimal
    entry_count: int


def booked_amounts(
    db: Session, *, tenant_id: uuid.UUID, stock_item_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, BookedAmounts]:
    """What the Wagenbuch holds of each car, by stock item id, for the cars with a line (KAN-926,
    KAN-1727): one query for a page."""

    if not stock_item_ids:
        return {}
    of_direction = {
        direction: func.coalesce(
            func.sum(StockItemLedger.amount).filter(StockItemLedger.direction == direction), Decimal("0.00")
        )
        for direction in LedgerDirection
    }
    rows = db.execute(
        select(
            StockItemLedger.stock_item_id,
            of_direction[LedgerDirection.COST],
            of_direction[LedgerDirection.REVENUE],
            func.count(),
        )
        .where(StockItemLedger.tenant_id == tenant_id, StockItemLedger.stock_item_id.in_(stock_item_ids))
        .group_by(StockItemLedger.stock_item_id)
    )
    return {
        item_id: BookedAmounts(costs=costs, revenues=revenues, entry_count=count)
        for item_id, costs, revenues, count in rows
    }


def landed_cost_totals(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    stock_item_ids: list[uuid.UUID],
    booked_until: dt.datetime | None = None,
) -> dict[uuid.UUID, Decimal]:
    """KAN-920 (ADR-254): what each car cost to acquire beyond its Einstandspreis — the sum of its
    Wagenbuch `landed_cost` lines, counter-entries included (a storno nets the purchase's own out).
    One query for a page of cars, by stock item id; every id asked is in the answer, CHF 0 when it
    has no line. With `booked_until`, only the lines written up to that moment."""

    totals: dict[uuid.UUID, Decimal] = dict.fromkeys(stock_item_ids, Decimal(0))
    if not stock_item_ids:
        return totals
    lines = select(StockItemLedger.stock_item_id, func.sum(StockItemLedger.amount)).where(
        StockItemLedger.tenant_id == tenant_id,
        StockItemLedger.stock_item_id.in_(stock_item_ids),
        StockItemLedger.category == LedgerCategory.LANDED_COST,
    )
    if booked_until is not None:
        lines = lines.where(StockItemLedger.created_at <= booked_until)
    rows = db.execute(lines.group_by(StockItemLedger.stock_item_id)).all()
    for stock_item_id, total in rows:
        totals[stock_item_id] = Decimal(total or 0)
    return totals


def reverse_purchase_entries(
    db: Session, *, item: StockItem, occurred_at: dt.datetime, actor_id: uuid.UUID | None
) -> list[StockItemLedger]:
    """KAN-146 (FR-I-05: the acquisition entries are reversed by append, never
    edited): one counter-entry — same category, negated amount — for every
    `einstandspreis` entry of this item not reversed yet, and (KAN-920) every
    `landed_cost` line a purchase booking posted (its «Nebenkosten», key
    `purchase:…`; a hand-booked one stays — it was paid whatever happens to the
    purchase), keyed
    `storno:<the reversed entry's id>`, so the counter-entry names the entry
    it reverses and a second reversal of it cannot be written (an id, not the
    entry's own key: a hand-booked key may already use the column's 200
    characters). That is the
    booking's automatic entry and, for a car bought before KAN-146, the
    Einstandspreis a colleague booked by hand then (the category was
    hand-bookable until KAN-146); after the storno the car's Einstandspreis
    nets to zero either way. Counter-entries themselves are never reversed."""

    entries = list(
        db.scalars(
            select(StockItemLedger)
            .where(
                StockItemLedger.tenant_id == item.tenant_id,
                StockItemLedger.stock_item_id == item.id,
                or_(
                    StockItemLedger.category == LedgerCategory.EINSTANDSPREIS,
                    and_(
                        StockItemLedger.category == LedgerCategory.LANDED_COST,
                        StockItemLedger.source_ref.startswith(PURCHASE_SOURCE_REF_PREFIX, autoescape=True),
                    ),
                ),
                ~StockItemLedger.source_ref.startswith(STORNO_SOURCE_REF_PREFIX, autoescape=True),
            )
            .order_by(StockItemLedger.created_at, StockItemLedger.id)
        ).all()
    )
    if not entries:
        return []
    reversed_refs = set(
        db.scalars(
            select(StockItemLedger.source_ref).where(
                StockItemLedger.tenant_id == item.tenant_id,
                StockItemLedger.source_ref.in_([f"{STORNO_SOURCE_REF_PREFIX}{entry.id}" for entry in entries]),
            )
        ).all()
    )
    return [
        _add_entry(
            db,
            item=item,
            category=entry.category,
            amount=-entry.amount,
            occurred_at=occurred_at,
            source_ref=f"{STORNO_SOURCE_REF_PREFIX}{entry.id}",
            actor_id=actor_id,
            is_auto=True,
        )
        for entry in entries
        if f"{STORNO_SOURCE_REF_PREFIX}{entry.id}" not in reversed_refs
    ]


def list_ledger_entries(db: Session, *, tenant_id: uuid.UUID, stock_item_id: uuid.UUID) -> list[StockItemLedger]:
    return list(
        db.scalars(
            select(StockItemLedger)
            .where(StockItemLedger.tenant_id == tenant_id, StockItemLedger.stock_item_id == stock_item_id)
            .order_by(StockItemLedger.occurred_at.desc(), StockItemLedger.created_at.desc())
        ).all()
    )
