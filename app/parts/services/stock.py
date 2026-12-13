"""The shelf's one writer (KAN-965 PR-1; Aftersales build slice 2, section 3.4; decisions 95,
103, 221; ADR-260 (6), ADR-274 (1)–(3), ADR-276, ADR-363).

Every change of a shelf goes through here, and nowhere else writes `parts_stock` or
`parts_stock_movement`:

1. **`lock_stock`** first takes the articles' rows `FOR KEY SHARE` (in the order of their ids), then
   the stock rows a change touches `FOR UPDATE`, in the order of (article, location), creating a
   row the first time a stock article is touched at a location — so two receipts at the same
   moment both count (check 202), and two first receipts cannot both create the row. The
   articles come first because a first touch's foreign key would otherwise take that same lock
   after a stock row is held, while a writer of the article (a merge) holds the article and
   waits for the stock row (ADR-363 (4)). Held and free are never stored (decision 95); the holds of KAN-965 PR-3 work them out
   under this lock.
2. **One function per kind** appends the movement and moves the row with it, in the caller's
   transaction (it flushes; the caller commits):
   - `receive` — pieces come in at their purchase price, on a purchase order line (decision
     101). The average blends; on a level of zero or below the price becomes the average
     (decision 103).
   - `book_out` — pieces leave at the average of that moment, for one line of an order; the
     average does not change. The level may go below zero (ruling 66). On a shelf where nothing
     has yet come in with a value the cost is 0 and the booking is marked «cost missing»
     (section 3.3, «Cost»).
   - `take_back` — a booking comes back at the unit value it left with (decision 221), at most
     what it booked; it blends like a receipt.
3. **No rule loses or creates value** (ADR-274 (3); ADR-363 (3)): pieces coming onto a level
   below zero set the average, and the pieces booked out before keep the cost they left with —
   the difference, «level before × (new average − old average)» (an average never set counting
   as 0, the cost those bookings took), is a movement «value difference» of its own, naming the
   movement that caused it. Its value is the change of the shelf's value; the money tally counts
   it negated, as money gone to the difference. At level −1 and CHF 5.00, a receipt of 10 at
   CHF 6.00 leaves 9 at CHF 6.00 and a value difference of −1.00 (check 203).

**Arithmetic** (ADR-260 (6), ADR-363 (1)–(2)): the average is rounded half-up to ten decimals at
each blend and at nothing else; a value is quantity × unit value, exact at thirteen; the row's value
is the exact sum of its movements' values. Rounding the average leaves a residue far below a Rappen
between the value and on hand × average; it stays in the value and is never booked.

**Not here yet** (KAN-965 PR-2 to PR-6, KAN-1007): the goods receipt dialog and its purchase order,
the stock correction, numbers, holds, the module switch, the facts for Finance — each calls these
functions. Before PR-2 lets anything create a stock row: an article merge moves stock (ruling 205,
`article_merge.py`) and «not kept here any more» is refused while there is stock (decision 204,
`articles.py`). Inputs come checked by `field_rules`; the scale is asserted here.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Context, Decimal, localcontext

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.core.uuid7 import uuid7
from app.parts.models.article import Article, ArticleKind
from app.parts.models.article_location import ArticleLocation, PartsLocation
from app.parts.models.purchase import PurchaseOrder, PurchaseOrderLine
from app.parts.models.stock import (
    AVERAGE_SCALE,
    Stock,
    StockMovement,
    StockMovementKind,
    ValueDifferenceReason,
)
from app.parts.services.article_prices import actor_name

# (article id, Parts location id): what a stock row is the row of.
StockKey = tuple[uuid.UUID, uuid.UUID]

_AVERAGE_QUANTUM = Decimal(1).scaleb(-AVERAGE_SCALE)
# Wide enough that no product or quotient of stored figures is rounded on the way (a value has 32
# digits, a level 12, an average 20): only the average's own rounding, written below, rounds.
_EXACT = Context(prec=80)


class NotAStockArticle(ValueError):
    """The article is not kept on the shelf at that location in this Betrieb."""


class MoreThanBooked(ValueError):
    """A take-back of more than the booking still has out."""


@dataclass(frozen=True)
class Posted:
    """What one change wrote: its movement, and the value difference it caused, if any."""

    movement: StockMovement
    difference: StockMovement | None


# --- the lock -------------------------------------------------------------------------------------


def _insert(db: Session):
    return postgresql_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert


def lock_stock(
    db: Session, *, dealership_id: uuid.UUID, keys: Iterable[StockKey], actor_id: uuid.UUID | None = None
) -> dict[StockKey, Stock]:
    """The stock rows of `keys`, each taken `FOR UPDATE`, **in the order of (article, location)** —
    the one order every writer of the shelf takes them in (`locks.py`), so no two can wait on
    each other. A row that does not exist yet is created first: the insert of a second writer
    waits on the first one's, then finds its row.

    Each key must name a stock article of the Betrieb kept at that location
    (`NotAStockArticle` otherwise)."""

    wanted = sorted(set(keys))
    # Before any stock row: the articles, shared, sorted — what every first touch's foreign key
    # would take later otherwise (ADR-363 (4)); held from here on, the checks below cannot be
    # overtaken by a writer of the article (its kind, «kept here»).
    articles = {
        article.id: article
        for article in db.scalars(
            select(Article)
            .where(Article.id.in_({article_id for article_id, _ in wanted}))
            .order_by(Article.id)
            .with_for_update(key_share=True)
            .execution_options(populate_existing=True)
        )
    }
    rows: dict[StockKey, Stock] = {}
    insert = _insert(db)
    for article_id, parts_location_id in wanted:
        article = articles.get(article_id)
        location = db.get(PartsLocation, parts_location_id)
        kept = db.scalar(
            select(ArticleLocation.id).where(
                ArticleLocation.article_id == article_id, ArticleLocation.parts_location_id == parts_location_id
            )
        )
        if (
            article is None
            or location is None
            or article.tenant_id != dealership_id
            or location.tenant_id != dealership_id
            or article.kind is not ArticleKind.STOCK
            or kept is None
        ):
            raise NotAStockArticle(
                f"article {article_id} is not kept on the shelf at Parts location {parts_location_id}"
            )
        db.execute(
            insert(Stock)
            .values(
                id=uuid7(),
                tenant_id=dealership_id,
                article_id=article_id,
                parts_location_id=parts_location_id,
                on_hand=Decimal(0),
                average=None,
                value=Decimal(0),
                last_sequence=0,
                created_by=actor_id,
                updated_by=actor_id,
            )
            .on_conflict_do_nothing(index_elements=["article_id", "parts_location_id"])
        )
        row = db.scalars(
            select(Stock)
            .where(Stock.article_id == article_id, Stock.parts_location_id == parts_location_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).one()
        rows[(article_id, parts_location_id)] = row
    return rows


# --- the arithmetic -------------------------------------------------------------------------------


def _blended(level: Decimal, average: Decimal | None, quantity: Decimal, unit_value: Decimal) -> Decimal:
    """The average after `quantity` came in at `unit_value` (decision 103; ADR-260 (6))."""

    if average is None or level <= 0:
        return unit_value
    with localcontext(_EXACT):
        exact = (level * average + quantity * unit_value) / (level + quantity)
    return exact.quantize(_AVERAGE_QUANTUM, rounding=ROUND_HALF_UP)


def _times(quantity: Decimal, unit_value: Decimal) -> Decimal:
    """Exact: every operator on a Decimal — a unary minus too — rounds to the context's precision,
    and the default context keeps 28 digits where a value may have 32."""

    with localcontext(_EXACT):
        return quantity * unit_value


def _append(
    db: Session,
    stock: Stock,
    *,
    kind: StockMovementKind,
    quantity: Decimal,
    unit_value: Decimal | None,
    value: Decimal,
    average_after: Decimal | None,
    actor_id: uuid.UUID | None,
    actor_label: str | None,
    **fields: object,
) -> StockMovement:
    with localcontext(_EXACT):
        stock.on_hand = stock.on_hand + quantity
        stock.value = stock.value + value
    stock.average = average_after
    stock.last_sequence += 1
    stock.updated_by = actor_id
    movement = StockMovement(
        id=uuid7(),
        tenant_id=stock.tenant_id,
        stock_id=stock.id,
        sequence=stock.last_sequence,
        kind=kind,
        quantity=quantity,
        unit_value=unit_value,
        value=value,
        on_hand_after=stock.on_hand,
        average_after=stock.average,
        value_after=stock.value,
        actor_id=actor_id,
        actor_label=actor_label,
        **fields,
    )
    db.add(movement)
    return movement


_QUANTITY_SCALE, _PRICE_SCALE = 3, 4


def _check_scale(name: str, value: Decimal, scale: int) -> None:
    """A figure with more decimals than its column keeps would be rounded by the database once in
    the movement and once in the row, differently; the callers pass `field_rules`-checked values."""

    if value != value.quantize(Decimal(1).scaleb(-scale)):
        raise ValueError(f"{name} has more than {scale} decimals: {value}")


def _inflow(
    db: Session,
    stock: Stock,
    *,
    kind: StockMovementKind,
    quantity: Decimal,
    unit_value: Decimal,
    actor_id: uuid.UUID | None,
    **fields: object,
) -> Posted:
    if quantity <= 0:
        raise ValueError(f"pieces come in above zero, not {quantity}")
    if unit_value < 0:
        raise ValueError(f"no unit value is below zero, not {unit_value}")
    _check_scale("a quantity", quantity, _QUANTITY_SCALE)
    level, before = stock.on_hand, stock.average
    after = _blended(level, before, quantity, unit_value)
    label = actor_name(db, dealership_id=stock.tenant_id, user_id=actor_id)
    movement = _append(
        db,
        stock,
        kind=kind,
        quantity=quantity,
        unit_value=unit_value,
        value=_times(quantity, unit_value),
        average_after=after,
        actor_id=actor_id,
        actor_label=label,
        **fields,
    )
    difference = None
    # ADR-274 (3): the pieces booked out below zero left at `before` — at 0, «cost missing», where
    # nothing had come in with a value — and keep that cost; the shelf now counts them at `after`.
    # Above or at zero nothing was booked out uncovered.
    left_at = before if before is not None else Decimal(0)
    if level < 0 and after != left_at:
        with localcontext(_EXACT):
            amount = level * (after - left_at)
        difference = _append(
            db,
            stock,
            kind=StockMovementKind.VALUE_DIFFERENCE,
            quantity=Decimal(0),
            unit_value=None,
            value=amount,
            average_after=after,
            actor_id=actor_id,
            actor_label=label,
            difference_reason=ValueDifferenceReason.INFLOW_BELOW_ZERO,
            caused_by_id=movement.id,
        )
    db.flush()
    return Posted(movement=movement, difference=difference)


# --- the kinds ------------------------------------------------------------------------------------


def receive(
    db: Session,
    stock: Stock,
    *,
    quantity: Decimal,
    unit_price: Decimal,
    purchase_order_line_id: uuid.UUID,
    actor_id: uuid.UUID | None,
) -> Posted:
    """Pieces onto the shelf at their purchase price (net, per stock unit), on a line of a
    purchase order of this article and location (decision 101). `stock` is locked."""

    line = db.get(PurchaseOrderLine, purchase_order_line_id)
    order = db.get(PurchaseOrder, line.purchase_order_id) if line is not None else None
    if (
        line is None
        or order is None
        or line.tenant_id != stock.tenant_id
        or line.article_id != stock.article_id
        or order.parts_location_id != stock.parts_location_id
    ):
        raise ValueError("a receipt names a purchase order line of its article and location")
    _check_scale("a purchase price", unit_price, _PRICE_SCALE)
    return _inflow(
        db,
        stock,
        kind=StockMovementKind.RECEIVED,
        quantity=quantity,
        unit_value=unit_price,
        actor_id=actor_id,
        purchase_order_line_id=line.id,
    )


def book_out(
    db: Session,
    stock: Stock,
    *,
    quantity: Decimal,
    purpose_reference: uuid.UUID,
    order_number: str | None,
    actor_id: uuid.UUID | None,
) -> Posted:
    """Pieces off the shelf for one line of an order, at the average of this moment, which the
    booking keeps as its unit value (ADR-260 (6)). Goes through when nothing is on hand (ruling
    66); where nothing has ever come in with a value its cost is 0 and it is marked «cost
    missing» (section 3.3). `stock` is locked."""

    if quantity <= 0:
        raise ValueError(f"a booking takes pieces above zero, not {quantity}")
    _check_scale("a quantity", quantity, _QUANTITY_SCALE)
    cost_missing = stock.average is None
    unit_value = Decimal(0) if stock.average is None else stock.average
    movement = _append(
        db,
        stock,
        kind=StockMovementKind.BOOKED_OUT,
        quantity=-quantity,
        unit_value=unit_value,
        value=_times(-quantity, unit_value),
        average_after=stock.average,
        actor_id=actor_id,
        actor_label=actor_name(db, dealership_id=stock.tenant_id, user_id=actor_id),
        purpose_reference=purpose_reference,
        order_number=order_number,
        cost_missing=cost_missing,
    )
    db.flush()
    return Posted(movement=movement, difference=None)


def still_out(db: Session, booking: StockMovement) -> Decimal:
    """What a booking still has out: its pieces less every take-back naming it."""

    taken_back = db.scalar(
        select(func.coalesce(func.sum(StockMovement.quantity), 0)).where(
            StockMovement.reverses_id == booking.id, StockMovement.kind == StockMovementKind.BOOKING_TAKEN_BACK
        )
    )
    with localcontext(_EXACT):
        return -booking.quantity - Decimal(taken_back or 0)


def take_back(
    db: Session,
    stock: Stock,
    *,
    booking_id: uuid.UUID,
    quantity: Decimal,
    actor_id: uuid.UUID | None,
) -> Posted:
    """Pieces of a booking back onto the shelf at the unit value it left with (decision 221), at
    most what it still has out (`MoreThanBooked`). `stock` is locked — the booking's own row, so
    two take-backs of one booking cannot both pass the check."""

    booking = db.get(StockMovement, booking_id)
    if booking is None or booking.stock_id != stock.id or booking.kind is not StockMovementKind.BOOKED_OUT:
        raise ValueError("a take-back names a booking of this stock row")
    if quantity > still_out(db, booking):
        raise MoreThanBooked(f"booking {booking.id} has {still_out(db, booking)} out, not {quantity}")
    assert booking.unit_value is not None
    return _inflow(
        db,
        stock,
        kind=StockMovementKind.BOOKING_TAKEN_BACK,
        quantity=quantity,
        unit_value=booking.unit_value,
        actor_id=actor_id,
        reverses_id=booking.id,
        purpose_reference=booking.purpose_reference,
        order_number=booking.order_number,
    )
