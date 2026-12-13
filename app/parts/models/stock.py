"""The shelf: one locked row per stock article and location, and its journal (KAN-965 PR-1;
Aftersales build slice 2, sections 3.4 and 3.11; decisions 95, 103, 221; ADR-260 (6), ADR-274
(1)–(3), ADR-276, ADR-363).

**`parts_stock`** — per stock article and Parts location: on hand, the running average and the
value (ADR-274 (1)). Every change of the shelf takes this row `FOR UPDATE` first
(`services/stock.py`, `locks.py`), so two receipts at once both count. It is the journal's
running total: on hand is the sum of the movements' quantities, the value the sum of their
values; the nightly reconciliation compares them (ADR-274 (2)). Held and free are never stored
(decision 95) — they are worked out from the open holds under this lock (KAN-965 PR-3).

- **On hand** may stand below zero: a booking goes through when nothing is on hand (ruling 66).
- **The average** is stored at `Numeric(20,10)`, rounded half-up at each receipt — the average
  itself, not a value to divide, because it must outlive a level of zero (ADR-260 (6)). None
  until the first piece has come in with a value.
- **The value** is exact: a quantity has three decimals and a unit value ten, so a movement's
  value is exact at thirteen (`Numeric(32,13)`), and the row's value is their sum. It equals on
  hand × average up to the sub-Rappen residue that rounding the average at a receipt leaves;
  that residue is kept, never booked as a difference (ADR-363 (2)).

**`parts_stock_movement`** — the journal, append-only at the database (ADR-276): kind, signed
quantity, unit value, signed value, the level, the average and the value after it, who, when,
what it was for, and the purchase order line a receipt came on (decision 101). A mistake is
corrected by a new movement. Each row of one stock row has a rising `sequence`.

**A value difference is a movement of its own** (ADR-274 (3)), quantity zero, with its reason and
the movement that caused it: pieces coming onto a level of zero or below set the average
(decision 103), and the pieces booked out before keep the cost they left with — so the shelf's
value moves by «level before × (new average − old average)», which is that movement's value.
Level −1 at CHF 5.00 and a receipt of 10 at CHF 6.00: on hand 9 at CHF 6.00, value 54.00, and a
value difference of −1.00 (check 203). A booking from a shelf where nothing has yet come in with
a value costs 0 and is marked «cost missing» (section 3.3); a later receipt below zero counts those
pieces from 0.

**Sign:** a movement's value is the change of the shelf's value. The money tally of ADR-274 (6)
counts a value difference negated — CHF 1.00 gone to the difference, as section 3.4 says it.
"""

import datetime as dt
import enum
import uuid
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, ForeignKeyConstraint, Integer, Numeric, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.append_only import refuse_changes_on
from app.core.base import PrimaryKeyMixin, TimestampMixin, utcnow
from app.core.enum_type import StoredEnum
from app.core.types import GUID, UTCDateTime
from app.db import Base
from app.parts.models.purchase import LABEL_LENGTH, ORDER_NUMBER_LENGTH
from app.parts.models.tenancy import PartsTenantMixin

# A quantity (ADR-261 (1)).
QUANTITY = Numeric(12, 3)
# The running average and the unit value a booking left with (ADR-260 (6)).
AVERAGE_PRECISION, AVERAGE_SCALE = 20, 10
# Quantity (3 decimals) × unit value (10 decimals): exact at thirteen (ADR-363 (1)).
STOCK_VALUE_PRECISION, STOCK_VALUE_SCALE = 32, 13


class StockMovementKind(str, enum.Enum):
    """What changed the shelf. The later pull requests of KAN-965 and KAN-1007 add their kinds (the
    stock correction, the write-off, the count, opening stock, a return) with the columns each
    needs — a number, a reason — through `services/stock.py`."""

    # Pieces came onto the shelf at their purchase price, on a purchase order line (decision 101).
    RECEIVED = "received"
    # Pieces left the shelf for an order's line at the average of that moment.
    BOOKED_OUT = "booked_out"
    # A booking came back at the unit value it left with (decision 221); names the booking.
    BOOKING_TAKEN_BACK = "booking_taken_back"
    # Quantity zero: the value the shelf gained or lost by a rule of ADR-274 (3).
    VALUE_DIFFERENCE = "value_difference"


class ValueDifferenceReason(str, enum.Enum):
    """Why a value difference was written (ADR-274 (3); ADR-363 (3))."""

    # Pieces came in on a level below zero: the pieces booked out before keep their cost.
    INFLOW_BELOW_ZERO = "inflow_below_zero"


class Stock(PrimaryKeyMixin, PartsTenantMixin, TimestampMixin, Base):
    """One stock article at one Parts location: the row every change of its shelf locks first."""

    __tablename__ = "parts_stock"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_parts_stock_id_tenant_id"),
        UniqueConstraint("article_id", "parts_location_id", name="uq_parts_stock_article_location"),
        ForeignKeyConstraint(
            ["article_id", "tenant_id"],
            ["parts_article.id", "parts_article.tenant_id"],
            name="fk_parts_stock_article",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["parts_location_id", "tenant_id"],
            ["parts_location.id", "parts_location.tenant_id"],
            name="fk_parts_stock_location",
            ondelete="RESTRICT",
        ),
        CheckConstraint("last_sequence >= 0", name="ck_parts_stock_last_sequence"),
        CheckConstraint("average IS NULL OR average >= 0", name="ck_parts_stock_average"),
        # Nothing has come in with a value yet: nothing can have a value.
        CheckConstraint("average IS NOT NULL OR value = 0", name="ck_parts_stock_value_needs_average"),
    )

    article_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    parts_location_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    on_hand: Mapped[Decimal] = mapped_column(QUANTITY, nullable=False, default=Decimal(0))
    average: Mapped[Decimal | None] = mapped_column(Numeric(AVERAGE_PRECISION, AVERAGE_SCALE), nullable=True)
    value: Mapped[Decimal] = mapped_column(
        Numeric(STOCK_VALUE_PRECISION, STOCK_VALUE_SCALE), nullable=False, default=Decimal(0)
    )
    # The sequence of the newest movement; 0 before the first.
    last_sequence: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class StockMovement(PrimaryKeyMixin, PartsTenantMixin, Base):
    """One change of a shelf (ADR-274 (2)). Never changed, never deleted (ADR-276)."""

    __tablename__ = "parts_stock_movement"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_parts_stock_movement_id_tenant_id"),
        UniqueConstraint("stock_id", "sequence", name="uq_parts_stock_movement_stock_sequence"),
        ForeignKeyConstraint(
            ["stock_id", "tenant_id"],
            ["parts_stock.id", "parts_stock.tenant_id"],
            name="fk_parts_stock_movement_stock",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["purchase_order_line_id", "tenant_id"],
            ["parts_purchase_order_line.id", "parts_purchase_order_line.tenant_id"],
            name="fk_parts_stock_movement_purchase_order_line",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["reverses_id", "tenant_id"],
            ["parts_stock_movement.id", "parts_stock_movement.tenant_id"],
            name="fk_parts_stock_movement_reverses",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["caused_by_id", "tenant_id"],
            ["parts_stock_movement.id", "parts_stock_movement.tenant_id"],
            name="fk_parts_stock_movement_caused_by",
            ondelete="RESTRICT",
        ),
        CheckConstraint("sequence >= 1", name="ck_parts_stock_movement_sequence"),
        CheckConstraint("unit_value IS NULL OR unit_value >= 0", name="ck_parts_stock_movement_unit_value"),
        CheckConstraint("average_after IS NULL OR average_after >= 0", name="ck_parts_stock_movement_average_after"),
        # Every piece is counted at a value: only a value difference moves no pieces and has none.
        CheckConstraint(
            "(kind = 'value_difference') = (unit_value IS NULL)", name="ck_parts_stock_movement_unit_value_kind"
        ),
        CheckConstraint("(kind = 'value_difference') = (quantity = 0)", name="ck_parts_stock_movement_quantity_kind"),
        CheckConstraint(
            "(kind = 'value_difference') = (difference_reason IS NOT NULL)",
            name="ck_parts_stock_movement_difference_reason",
        ),
        CheckConstraint(
            "(kind = 'value_difference') = (caused_by_id IS NOT NULL)", name="ck_parts_stock_movement_caused_by"
        ),
        # What comes in comes in, what goes out goes out.
        CheckConstraint(
            "kind NOT IN ('received', 'booking_taken_back') OR quantity > 0", name="ck_parts_stock_movement_inflow"
        ),
        CheckConstraint("kind <> 'booked_out' OR quantity < 0", name="ck_parts_stock_movement_outflow"),
        # Decision 101: a receipt is on a purchase order line; nothing else names one.
        CheckConstraint(
            "(kind = 'received') = (purchase_order_line_id IS NOT NULL)",
            name="ck_parts_stock_movement_purchase_order_line",
        ),
        CheckConstraint(
            "(kind = 'booking_taken_back') = (reverses_id IS NOT NULL)", name="ck_parts_stock_movement_reverses"
        ),
        # A booking and its take-back say what they were for: one line of an order (ADR-275 (3)).
        CheckConstraint(
            "(kind IN ('booked_out', 'booking_taken_back')) = (purpose_reference IS NOT NULL)",
            name="ck_parts_stock_movement_purpose",
        ),
        CheckConstraint("order_number IS NULL OR purpose_reference IS NOT NULL", name="ck_parts_stock_movement_order"),
        # Section 3.3: a booking from a shelf nothing has come onto with a value costs 0, marked.
        CheckConstraint(
            "cost_missing = false OR (kind = 'booked_out' AND unit_value = 0)",
            name="ck_parts_stock_movement_cost_missing",
        ),
    )

    stock_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[StockMovementKind] = mapped_column(StoredEnum(StockMovementKind, length=32), nullable=False)
    # Signed, in stock units: above zero onto the shelf, below zero off it.
    quantity: Mapped[Decimal] = mapped_column(QUANTITY, nullable=False)
    # Per stock unit, net; none for a value difference.
    unit_value: Mapped[Decimal | None] = mapped_column(Numeric(AVERAGE_PRECISION, AVERAGE_SCALE), nullable=True)
    # Signed: what the shelf's value changed by — quantity × unit value, or the difference.
    value: Mapped[Decimal] = mapped_column(Numeric(STOCK_VALUE_PRECISION, STOCK_VALUE_SCALE), nullable=False)
    on_hand_after: Mapped[Decimal] = mapped_column(QUANTITY, nullable=False)
    average_after: Mapped[Decimal | None] = mapped_column(Numeric(AVERAGE_PRECISION, AVERAGE_SCALE), nullable=True)
    value_after: Mapped[Decimal] = mapped_column(Numeric(STOCK_VALUE_PRECISION, STOCK_VALUE_SCALE), nullable=False)
    # A booking at cost 0 because nothing had come onto the shelf with a value (section 3.3).
    cost_missing: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    difference_reason: Mapped[ValueDifferenceReason | None] = mapped_column(
        StoredEnum(ValueDifferenceReason, length=32), nullable=True
    )
    # A value difference names the movement whose rule wrote it.
    caused_by_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True, index=True)
    # A take-back names the booking it returns (at that booking's unit value).
    reverses_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True, index=True)
    purchase_order_line_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True, index=True)
    # What it was for (ADR-275 (3)): the order's opaque line reference and its number.
    purpose_reference: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        nullable=True,
        comment="Owned by the aftersales context (the order's position id), opaque to Parts. No DB-level FK.",
    )
    order_number: Mapped[str | None] = mapped_column(String(ORDER_NUMBER_LENGTH), nullable=True)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the platform context (User.id). No DB-level FK."
    )
    # The name as it was, kept for good.
    actor_label: Mapped[str | None] = mapped_column(String(LABEL_LENGTH), nullable=True)
    recorded_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)


refuse_changes_on(StockMovement.__table__)  # type: ignore[arg-type]
