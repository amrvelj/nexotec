"""KAN-963 (ADR-267 (1)): `parts_supplier` is the only Parts table that holds a contact's id.

A supplier is a contact (decision 113). Parts copies that id, with its label and stamp, exactly
once — on `parts_supplier`, one row per Betrieb and contact. Every other Parts table that names
a supplier (an article's supplier number, its preferred supplier, later a purchase order, a
delivery, a return) points at that row by a foreign key inside the context. So **one** label is
refreshed nightly, **one** row moves when two contacts merge, and reconciliation checks **one**
reference: a second copy of the id on another table would be missed by all three, silently.

What this reads: the shared metadata. A column of a `parts_*` table is taken to name a contact
when its name says so (`contact` in it) or its owner comment does (the three-column pattern's
«Owned by the contact context»). A contact's id kept under another name and without the owner
comment passes — rule 2 asks for the comment, and the reviewer reads the model.
"""

from __future__ import annotations

from collections.abc import Iterable

_PREFIX = "parts_"
_HOME = "parts_supplier"
# The three-column pattern, once (rule 2): the id, its label, the label's stamp.
_AT_HOME = frozenset({"contact_id", "contact_label", "contact_label_refreshed_at"})


def contact_columns_out_of_place(columns: Iterable[tuple[str, str, str | None]]) -> list[str]:
    """`columns` is (table, column, the column's comment) for every column of the metadata."""

    found: list[str] = []
    for table, column, comment in sorted(columns, key=lambda item: item[:2]):
        if not table.startswith(_PREFIX):
            continue
        names_contact = "contact" in column.lower() or "contact context" in (comment or "").lower()
        if not names_contact:
            continue
        if table == _HOME and column in _AT_HOME:
            continue
        found.append(
            f"{table}.{column} names a contact: in Parts only {_HOME} does (ADR-267) — "
            f"point at its row by a foreign key instead"
        )
    return found


def _columns() -> list[tuple[str, str, str | None]]:
    import app.model_registry  # noqa: F401 — maps every context's models
    from app.db import Base

    return [
        (table.name, column.name, column.comment) for table in Base.metadata.tables.values() for column in table.columns
    ]


def test_only_the_supplier_row_names_a_contact():
    columns = _columns()
    at_home = {column for table, column, _comment in columns if table == _HOME}
    # The walk saw the table it guards, with the pattern whole.
    assert _AT_HOME <= at_home, sorted(_AT_HOME - at_home)

    assert contact_columns_out_of_place(columns) == []


def test_a_second_copy_of_the_contacts_id_would_fail():
    planted = [
        ("parts_supplier", "contact_id", "Owned by the contact context (Contact.id). No DB-level FK."),
        ("parts_supplier", "contact_label", None),
        ("parts_supplier", "contact_label_refreshed_at", None),
        ("parts_supplier", "billing_contact_id", None),  # a second contact on the home table
        ("parts_article_supplier_number", "contact_id", None),  # the id copied onto a child
        ("parts_purchase_order", "supplier_ref", "Owned by the contact context (Contact.id). No DB-level FK."),
        ("parts_article", "supplier_id", None),  # a foreign key to parts_supplier: as it should be
        ("stock_item", "supplier_contact_id", "Owned by the contact context"),  # another context's own business
    ]

    problems = contact_columns_out_of_place(planted)

    assert [problem.split(" names a contact")[0] for problem in problems] == [
        "parts_article_supplier_number.contact_id",
        "parts_purchase_order.supplier_ref",
        "parts_supplier.billing_contact_id",
    ]
