"""KAN-963 (ADR-267 (2)): `parts_location` is the only Parts table that holds a location's id.

A stock article is kept, and priced, per location of the Betrieb (decision 107; section 3.1).
Parts copies Platform's location id, with its name and stamp, exactly once — on
`parts_location`, one row per Betrieb and location. Every other Parts table that names a
location (a shelf row, a price, later a movement or a count) points at that row by a foreign
key inside the context (`parts_location_id`). So **one** name is refreshed nightly
(`parts.location_labels`), and reconciliation checks **one** reference: a second copy of the
id on another table would be missed by both, silently.

What this reads: the shared metadata. A column of a `parts_*` table is taken to name a
location when its name says so (`location` in it, other than the foreign key
`parts_location_id` to Parts' own row) or its owner comment does (the three-column pattern's
«Owned by the platform context (Location.id)»). A location's id kept under another name and
without the owner comment passes — rule 2 asks for the comment, and the reviewer reads the
model.
"""

from __future__ import annotations

from collections.abc import Iterable

_PREFIX = "parts_"
_HOME = "parts_location"
# The three-column pattern, once (rule 2): the id, its label, the label's stamp.
_AT_HOME = frozenset({"location_id", "location_label", "location_label_refreshed_at"})
# The foreign key to Parts' own row: how every other table names a location.
_OWN_ROW = "parts_location_id"


def location_columns_out_of_place(columns: Iterable[tuple[str, str, str | None]]) -> list[str]:
    """`columns` is (table, column, the column's comment) for every column of the metadata."""

    found: list[str] = []
    for table, column, comment in sorted(columns, key=lambda item: item[:2]):
        if not table.startswith(_PREFIX):
            continue
        by_name = "location" in column.lower() and column != _OWN_ROW
        by_comment = "location.id" in (comment or "").lower()
        if not (by_name or by_comment):
            continue
        if table == _HOME and column in _AT_HOME:
            continue
        found.append(
            f"{table}.{column} names a location: in Parts only {_HOME} does (ADR-267 (2)) — "
            f"point at its row by a foreign key ({_OWN_ROW}) instead"
        )
    return found


def _columns() -> list[tuple[str, str, str | None]]:
    import app.model_registry  # noqa: F401 — maps every context's models
    from app.db import Base

    return [
        (table.name, column.name, column.comment) for table in Base.metadata.tables.values() for column in table.columns
    ]


def own_row_columns_not_pointing_home(foreign_keys: Iterable[tuple[str, str, set[str]]]) -> list[str]:
    """`foreign_keys` is (table, column, the tables its foreign keys name) for every column of a
    `parts_*` table. A column named `parts_location_id` is let through above only because it
    points at Parts' own row — this holds it to that."""

    return [
        f"{table}.{column} is named for Parts' location row but is no foreign key to {_HOME}"
        for table, column, targets in sorted(foreign_keys, key=lambda item: item[:2])
        if table.startswith(_PREFIX) and column == _OWN_ROW and _HOME not in targets
    ]


def _foreign_keys() -> list[tuple[str, str, set[str]]]:
    import app.model_registry  # noqa: F401 — maps every context's models
    from app.db import Base

    return [
        (table.name, column.name, {key.column.table.name for key in column.foreign_keys})
        for table in Base.metadata.tables.values()
        for column in table.columns
    ]


def test_every_column_named_for_the_location_row_points_at_it():
    assert own_row_columns_not_pointing_home(_foreign_keys()) == []
    planted = [
        ("parts_article_price", "parts_location_id", {"parts_location"}),
        ("parts_count", "parts_location_id", set()),  # platform's id under Parts' name
    ]
    assert own_row_columns_not_pointing_home(planted) == [
        "parts_count.parts_location_id is named for Parts' location row but is no foreign key to parts_location"
    ]


def test_only_the_location_row_names_a_location():
    columns = _columns()
    at_home = {column for table, column, _comment in columns if table == _HOME}
    # The walk saw the table it guards, with the pattern whole, and the tables pointing at it.
    assert _AT_HOME <= at_home, sorted(_AT_HOME - at_home)
    assert {table for table, column, _comment in columns if column == _OWN_ROW} >= {
        "parts_article_location",
        "parts_article_price",
    }

    assert location_columns_out_of_place(columns) == []


def test_a_second_copy_of_the_locations_id_would_fail():
    planted = [
        ("parts_location", "location_id", "Owned by the platform context (Location.id). No DB-level FK."),
        ("parts_location", "location_label", None),
        ("parts_location", "location_label_refreshed_at", None),
        ("parts_location", "delivery_location_id", None),  # a second location on the home table
        ("parts_article_location", "location_id", None),  # the id copied onto a child
        ("parts_count", "site_ref", "Owned by the platform context (Location.id). No DB-level FK."),
        ("parts_article_price", "parts_location_id", None),  # a foreign key to parts_location: as it should be
        ("planning_resource", "location_id", "Owned by the platform context (Location.id)"),  # another context's
    ]

    problems = location_columns_out_of_place(planted)

    assert [problem.split(" names a location")[0] for problem in problems] == [
        "parts_article_location.location_id",
        "parts_count.site_ref",
        "parts_location.delivery_location_id",
    ]
