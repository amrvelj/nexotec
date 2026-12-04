"""KAN-963 (ADR-259; Aftersales build slice 2, section 10, decision 101): every purchase is a
purchase order from the first day — also the one the advisor never sees.

Whatever the garage buys (the part ordered from the workshop order, the refill for the shelf, a
goods receipt nobody ordered on screen) is a row of Parts' purchase order. A second way to record
that something was bought from a supplier would leave pieces outside the list «to order», outside
the supplier's open orders and outside the tally.

**What this test can say today, and what it cannot.** Ticket 1 of the slice builds no purchase,
so no behaviour exists to prove; the test binds the shape the later tickets must take:

- a `parts_*` table that holds **a supplier and a quantity** records something bought, delivered
  or owed, and must carry a NOT NULL reference to the purchase order (`purchase_order_id`, or
  `purchase_order_line_id`) — unless it *is* the purchase order (`parts_purchase_order`) or is
  listed in `_NOT_A_PURCHASE` with the reason why it is none;
- today no table of Parts matches, and `test_no_table_records_a_purchase_yet` says so — it fails
  the day the first one arrives, and is then replaced by a count that keeps the guard from
  passing on nothing.

The behaviour — that «ordered» from the order creates its purchase order in the background — is
proved in ticket 2 (KAN-964), and by the pieces tally, which refuses a piece «owed by a supplier»
that names no purchase order (`tests/parts/tally/pieces.py`).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

_PURCHASE_ORDER = "parts_purchase_order"
_REFERENCES = ("purchase_order_id", "purchase_order_line_id")
# A table that names a supplier and a quantity and records no purchase: table → why.
_NOT_A_PURCHASE: dict[str, str] = {}


@dataclass(frozen=True)
class Column:
    name: str
    nullable: bool


def _records_a_purchase(columns: Iterable[Column]) -> bool:
    names = [column.name for column in columns]
    return any("supplier" in name for name in names) and any("quantity" in name for name in names)


def without_purchase_order(tables: dict[str, list[Column]], *, exempt: dict[str, str]) -> list[str]:
    found: list[str] = []
    for table, columns in sorted(tables.items()):
        if not table.startswith("parts_") or table == _PURCHASE_ORDER or table in exempt:
            continue
        if not _records_a_purchase(columns):
            continue
        if not any(column.name in _REFERENCES and not column.nullable for column in columns):
            found.append(f"{table}: holds a supplier and a quantity and no NOT NULL {' / '.join(_REFERENCES)}")
    return found


def _parts_tables() -> dict[str, list[Column]]:
    import app.model_registry  # noqa: F401 — maps every context's models
    from app.db import Base

    return {
        table.name: [Column(column.name, bool(column.nullable)) for column in table.columns]
        for table in Base.metadata.tables.values()
        if table.name.startswith("parts_")
    }


def test_whatever_records_a_purchase_names_its_purchase_order():
    tables = _parts_tables()

    found = without_purchase_order(tables, exempt=_NOT_A_PURCHASE)

    assert not found, (
        "Every purchase is a purchase order (ADR-259, decision 101): reference the purchase order, "
        "or list the table in _NOT_A_PURCHASE with the reason it records none.\n" + "\n".join(found)
    )
    gone = sorted(set(_NOT_A_PURCHASE) - set(tables))
    assert not gone, f"_NOT_A_PURCHASE lists tables that no longer exist: {gone}"


def test_no_table_records_a_purchase_yet():
    """Ticket 1 builds no purchase. The day a table of Parts holds a supplier and a quantity, this
    fails: replace it with an assertion that the guard above judged at least that table."""

    judged = sorted(
        table
        for table, columns in _parts_tables().items()
        if table != _PURCHASE_ORDER and table not in _NOT_A_PURCHASE and _records_a_purchase(columns)
    )

    assert judged == [], f"The purchase-order guard now judges {judged}: pin them here instead of 'nothing yet'."


def test_a_purchase_beside_the_purchase_order_would_fail():
    tables = {
        "parts_purchase_order": [Column("supplier_contact_id", False), Column("ordered_quantity", False)],
        "parts_delivery_line": [
            Column("supplier_contact_id", False),
            Column("quantity", False),
            Column("purchase_order_line_id", False),
        ],
        "parts_goods_receipt": [Column("supplier_contact_id", False), Column("quantity", False)],
        "parts_direct_buy": [
            Column("supplier_label", False),
            Column("received_quantity", False),
            Column("purchase_order_id", True),
        ],
        "parts_return_line": [Column("supplier_contact_id", False), Column("quantity", False)],
        "parts_article_supplier_number": [Column("supplier_contact_id", False), Column("number", False)],
        "stock_item": [Column("supplier_contact_id", False), Column("quantity", False)],
    }

    found = without_purchase_order(tables, exempt={"parts_return_line": "a return sends pieces back"})

    assert found == [
        "parts_direct_buy: holds a supplier and a quantity and no NOT NULL purchase_order_id / purchase_order_line_id",
        "parts_goods_receipt: holds a supplier and a quantity and no NOT NULL purchase_order_id / purchase_order_line_id",
    ]
