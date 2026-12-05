"""KAN-963 (ADR-259; Aftersales build slice 2, section 10, decision 101): every purchase is a
purchase order from the first day — also the one the advisor never sees.

Whatever the garage buys (the part ordered from the workshop order, the refill for the shelf, a
goods receipt nobody ordered on screen) is a row of Parts' purchase order. A second way to record
that something was bought from a supplier would leave pieces outside the list «to order», outside
the supplier's open orders and outside the tally.

**What this test can say today, and what it cannot.** Ticket 1 of the slice builds no purchase,
so no behaviour exists to prove; the test binds the shape the later tickets must take, and it
does so by a **closed list** rather than by guessing from column names:

- every table of Parts (`parts_*`) is entered in `_PARTS_TABLES` with what it is to a purchase —
  a table missing there fails, so whoever adds one decides and writes it down;
- `PURCHASE` is the purchase order itself, and only `parts_purchase_order` may be it;
- `BOUND` is a table that records something bought, delivered, owed or sent back (a purchase
  order line, a delivery and its lines, a goods receipt, a return): it carries a NOT NULL
  `purchase_order_id` / `purchase_order_line_id`, or hangs by a NOT NULL foreign key under a
  table that is itself `BOUND` or the purchase order — so a header and its lines are both held;
- anything else carries the sentence that says why it records no purchase (an article's
  preferred supplier and minimum, a supplier's customer number).

Not seen here (stated, not hidden): a table **outside** `parts_*` — Aftersales' position keeps
the supplier and the purchase price the advisor chose before anything is ordered, and that it
then orders through Parts' purchase order is behaviour, proved in ticket 2 (KAN-964) and by the
pieces tally, which refuses a piece «owed by a supplier» that names no purchase order
(`tests/parts/tally/pieces.py`); and a table classified with a sentence that is not true — the
reviewer reads the sentence.
"""

from __future__ import annotations

from dataclasses import dataclass

_PURCHASE_ORDER = "parts_purchase_order"
_REFERENCES = ("purchase_order_id", "purchase_order_line_id")
PURCHASE = "the purchase order"
BOUND = "bound to a purchase order"

_UNBOUND = (
    "bound to a purchase order and carries no NOT NULL purchase_order_id / purchase_order_line_id, "
    "nor a NOT NULL foreign key to a table that does"
)

# Every table of Parts → PURCHASE, BOUND, or the sentence that says why it records no purchase.
# Ticket 1 has no table yet when this list is written; each pull request that adds one enters it.
_PARTS_TABLES: dict[str, str] = {}


@dataclass(frozen=True)
class Column:
    name: str
    nullable: bool
    # The table this column's foreign key points at, if it has one.
    references: str | None = None


def problems(tables: dict[str, list[Column]], *, classified: dict[str, str]) -> list[str]:
    found: list[str] = []
    parts = {table: columns for table, columns in tables.items() if table.startswith("parts_")}
    held = {table for table, what in classified.items() if what in (PURCHASE, BOUND)}
    for table in sorted(set(parts) | set(classified)):
        if table not in classified:
            found.append(f"{table}: not classified — is it the purchase order, bound to one, or no purchase (say why)?")
        elif table not in parts:
            found.append(f"{table}: classified and no such table of Parts exists")
        elif classified[table] == PURCHASE:
            if table != _PURCHASE_ORDER:
                found.append(f"{table}: only {_PURCHASE_ORDER} is the purchase order")
        elif classified[table] == BOUND:
            if not any(
                not column.nullable and (column.name in _REFERENCES or (column.references in held - {table}))
                for column in parts[table]
            ):
                found.append(f"{table}: {_UNBOUND}")
        elif len(classified[table].split()) < 3:
            found.append(f"{table}: records no purchase — say why, in a sentence")
    return found


def _parts_tables() -> dict[str, list[Column]]:
    import app.model_registry  # noqa: F401 — maps every context's models
    from app.db import Base

    return {
        table.name: [
            Column(
                column.name,
                bool(column.nullable),
                next((key.column.table.name for key in column.foreign_keys), None),
            )
            for column in table.columns
        ]
        for table in Base.metadata.tables.values()
        if table.name.startswith("parts_")
    }


def test_every_table_of_parts_is_the_purchase_order_bound_to_one_or_says_why_not():
    found = problems(_parts_tables(), classified=_PARTS_TABLES)

    assert not found, (
        "Every purchase is a purchase order (ADR-259, decision 101): enter the table in _PARTS_TABLES "
        "as PURCHASE, BOUND, or with the sentence that says why it records no purchase.\n" + "\n".join(found)
    )


def test_a_purchase_beside_the_purchase_order_would_fail():
    def column(name: str, *, nullable: bool = False, references: str | None = None) -> Column:
        return Column(name, nullable, references)

    tables = {
        "parts_purchase_order": [column("supplier_contact_id")],
        "parts_purchase_order_line": [
            column("purchase_order_id", references="parts_purchase_order"),
            column("quantity"),
        ],
        # A delivery booked against its purchase order, and its lines under it: both held.
        "parts_delivery": [column("purchase_order_id", references="parts_purchase_order")],
        "parts_delivery_line": [column("delivery_id", references="parts_delivery"), column("quantity")],
        # The header/line shape a goods receipt «nobody ordered» would take without the rule.
        "parts_goods_receipt": [column("supplier_contact_id"), column("delivery_note_number")],
        "parts_goods_receipt_line": [
            column("goods_receipt_id", references="parts_goods_receipt"),
            column("article_id"),
            column("quantity"),
            column("purchase_price"),
        ],
        # Bound only when somebody remembers: nullable.
        "parts_return_line": [column("purchase_order_line_id", nullable=True), column("quantity")],
        # Nobody decided.
        "parts_direct_purchase": [column("contact_id"), column("pieces")],
        # A supplier and a quantity, and no purchase.
        "parts_article_location": [column("preferred_supplier_contact_id", nullable=True), column("minimum_quantity")],
        "parts_second_order": [column("supplier_contact_id")],
        "parts_unit": [column("name")],
        # Not Parts': Stock's own purchase of a car is not this rule's.
        "stock_item": [column("supplier_contact_id"), column("quantity")],
    }

    found = problems(
        tables,
        classified={
            "parts_purchase_order": PURCHASE,
            "parts_purchase_order_line": BOUND,
            "parts_delivery": BOUND,
            "parts_delivery_line": BOUND,
            "parts_goods_receipt": BOUND,
            "parts_goods_receipt_line": BOUND,
            "parts_return_line": BOUND,
            "parts_article_location": "what the shelf should hold and whom to prefer; it buys nothing",
            "parts_second_order": PURCHASE,
            "parts_unit": "nope",
            "parts_hold": BOUND,
        },
    )

    assert found == [
        "parts_direct_purchase: not classified — is it the purchase order, bound to one, or no purchase (say why)?",
        f"parts_goods_receipt: {_UNBOUND}",
        "parts_hold: classified and no such table of Parts exists",
        f"parts_return_line: {_UNBOUND}",
        "parts_second_order: only parts_purchase_order is the purchase order",
        "parts_unit: records no purchase — say why, in a sentence",
    ]


def test_a_table_cannot_be_bound_by_pointing_at_itself():
    tables = {"parts_delivery": [Column("parent_delivery_id", False, "parts_delivery")]}

    assert problems(tables, classified={"parts_delivery": BOUND}) == [f"parts_delivery: {_UNBOUND}"]
