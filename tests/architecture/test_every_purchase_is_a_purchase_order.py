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
  order line, a delivery and its lines, a goods receipt, a return): it is **reached from the
  purchase order by NOT NULL foreign keys** — its own to `parts_purchase_order`, or to a table
  that is reached — so a header and its lines are both held, and two tables that only point at
  each other are not. A column merely named `purchase_order_id`, without the key, binds nothing;
- anything else carries the sentence that says why it records no purchase (an article's
  preferred supplier and minimum, a supplier's customer number).

Not seen here (stated, not hidden): a table **outside** `parts_*` — Aftersales' position keeps
the supplier and the purchase price the advisor chose before anything is ordered, and that it
then orders through Parts' purchase order is behaviour, proved in KAN-1006 (AS2-03) and by the
pieces tally, which refuses a piece «owed by a supplier» that names no purchase order
(`tests/parts/tally/pieces.py`); and a table classified with a sentence that is not true — the
reviewer reads the sentence.
"""

from __future__ import annotations

from dataclasses import dataclass

_PURCHASE_ORDER = "parts_purchase_order"
PURCHASE = "the purchase order"
BOUND = "bound to a purchase order"

_UNBOUND = "said to be bound to a purchase order, and no chain of NOT NULL foreign keys leads from it to one"

# Every table of Parts → PURCHASE, BOUND, or the sentence that says why it records no purchase.
# Each pull request that adds a table enters it.
_PARTS_TABLES: dict[str, str] = {
    "parts_unit": "A unit a quantity is counted in, with «takes decimals»: a name in the Betrieb's list, nothing bought.",
    "parts_article_group": "A group of articles with its markup and two ticks: a setting of the Betrieb, nothing bought.",
    "parts_reason": "A reason offered for a return, a correction, closing a rest or a write-off: the word, not the event.",
    "parts_starting_set": "The marker that one of Nexotec's starting sets (the units, the article groups) was copied into the Betrieb's lists once: no purchase.",
    "parts_supplier": "What the parts store knows about a supplier — our customer number, his shop, his periods: whom one buys from, not something bought.",
    "parts_article": "What can be bought and sold as a part — number, name, group, unit, pack: the thing a purchase names, not a purchase.",
    "parts_article_supplier_number": "The number a supplier knows an article by: how one would order it, not that anyone did.",
    "parts_article_alternative": "Two articles that stand in for each other: which part one could take instead, not that anything was bought.",
    "parts_location": "Parts' copy of a location's name, which the shelf rows and prices point at: a place, nothing bought.",
    "parts_article_location": "Where a stock article is kept at a location — storage place, minimum, target, the supplier one would order from: a wish for the shelf, not an order.",
    "parts_article_price": "A price of an article at a location as entered — purchase, list or by hand: what one would pay or ask, not a purchase (a purchase order line keeps its own price).",
    # KAN-1006 PR-1: a part bought for an order.
    "parts_purchase_order": PURCHASE,
    "parts_purchase_order_line": BOUND,
    "parts_purchase_share": BOUND,
    "parts_purchase_movement": BOUND,
    "parts_part_without_order": BOUND,
    # KAN-965 PR-1: the shelf (ADR-274 (1), (2)).
    "parts_stock": "One stock article at one location — on hand, the average, the value: the running total of its journal, which records what came in; the row itself buys nothing.",
    "parts_stock_movement": "The journal of the shelf: a receipt among its movements names the purchase order line it came on (a CHECK makes that key NOT NULL for kind «received», decision 101); a booking, a take-back and a value difference move pieces or value already bought and record no purchase.",
    "parts_purpose": "What a share is for — one line of an order, its number and the car: the reason a part is bought, never a purchase of its own (a purpose with no share bought nothing).",
}


@dataclass(frozen=True)
class Column:
    name: str
    nullable: bool
    # The table this column's foreign key points at, if it has one.
    references: str | None = None


def reached(parts: dict[str, list[Column]], *, bound: set[str]) -> set[str]:
    """The tables of `bound` that a chain of NOT NULL foreign keys ties to the purchase order."""

    held = {_PURCHASE_ORDER} & set(parts)
    while True:
        more = {
            table
            for table in bound - held
            if table in parts and any(not column.nullable and column.references in held for column in parts[table])
        }
        if not more:
            return held
        held |= more


def problems(tables: dict[str, list[Column]], *, classified: dict[str, str]) -> list[str]:
    found: list[str] = []
    parts = {table: columns for table, columns in tables.items() if table.startswith("parts_")}
    held = reached(parts, bound={table for table, what in classified.items() if what == BOUND})
    for table in sorted(set(parts) | set(classified)):
        if table not in classified:
            found.append(f"{table}: not classified — is it the purchase order, bound to one, or no purchase (say why)?")
        elif table not in parts:
            found.append(f"{table}: classified and no such table of Parts exists")
        elif classified[table] == PURCHASE:
            if table != _PURCHASE_ORDER:
                found.append(f"{table}: only {_PURCHASE_ORDER} is the purchase order")
        elif classified[table] == BOUND:
            if table not in held:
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
        "parts_return_line": [
            column("purchase_order_line_id", nullable=True, references="parts_purchase_order_line"),
            column("quantity"),
        ],
        # Named like the reference, and no key behind the name.
        "parts_credit_note": [column("purchase_order_id"), column("amount")],
        # Bound to each other, and to no purchase order.
        "parts_count": [column("count_line_id", references="parts_count_line")],
        "parts_count_line": [column("count_id", references="parts_count")],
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
            "parts_credit_note": BOUND,
            "parts_count": BOUND,
            "parts_count_line": BOUND,
            "parts_article_location": "what the shelf should hold and whom to prefer; it buys nothing",
            "parts_second_order": PURCHASE,
            "parts_unit": "nope",
            "parts_hold": BOUND,
        },
    )

    assert found == [
        f"parts_count: {_UNBOUND}",
        f"parts_count_line: {_UNBOUND}",
        f"parts_credit_note: {_UNBOUND}",
        "parts_direct_purchase: not classified — is it the purchase order, bound to one, or no purchase (say why)?",
        f"parts_goods_receipt: {_UNBOUND}",
        # Its header is held by nothing, so the lines under it are not either.
        f"parts_goods_receipt_line: {_UNBOUND}",
        "parts_hold: classified and no such table of Parts exists",
        f"parts_return_line: {_UNBOUND}",
        "parts_second_order: only parts_purchase_order is the purchase order",
        "parts_unit: records no purchase — say why, in a sentence",
    ]


def test_a_table_cannot_be_bound_by_pointing_at_itself():
    tables = {"parts_delivery": [Column("parent_delivery_id", False, "parts_delivery")]}

    assert problems(tables, classified={"parts_delivery": BOUND}) == [f"parts_delivery: {_UNBOUND}"]
