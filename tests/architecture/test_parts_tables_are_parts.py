"""KAN-963 (ADR-257; Aftersales build slice 2, section 10 «where the things live»): article,
article group, unit, the reason lists, the supplier's parts data, stock, movement, hold, purchase
order, delivery, return and the count belong to `parts`; the article position, the answer, the
limit, the part request and the events on the order belong to `aftersales`.

In the schema that reads: **every table of `app.parts` is named `parts_*`, and every `parts_*`
table is mapped by a class of `app.parts`.** The one writer per fact (rule 1) made visible — as
far as a name can show it:

- a table of Parts under another name, or a `parts_*` table declared by another context — as a
  mapped class or as a plain `Table(…)` on the shared metadata — fails here;
- **what a table is cannot be read from its name**: a hold declared by Aftersales as
  `service_order_part_hold`, or an article position declared by Parts as
  `parts_article_position`, passes. That is the reviewer's to see, with ADR-257's list in hand;
  the import rules (`test_parts_never_reads_the_order.py`, the import-linter) keep either from
  being useful on the wrong side.

The test reads the shared metadata and the mapped classes (`app.model_registry` imports every
context's models). A table created only by a migration is not in the metadata and is not seen.
"""

from __future__ import annotations

from collections.abc import Iterable

_PREFIX = "parts_"
_PACKAGE = "app.parts."


def misplaced(tables: Iterable[tuple[str, tuple[str, ...]]]) -> list[str]:
    """`tables` is (table name, the modules of the classes mapped to it) for every table of the
    metadata; a plain `Table(…)` has no module."""

    found: list[str] = []
    for table, modules in sorted(tables):
        prefixed = table.startswith(_PREFIX)
        if prefixed and not modules:
            found.append(f"table {table!r} carries Parts' prefix and no class of app/parts maps it")
        for module in modules:
            in_parts = module.startswith(_PACKAGE)
            if in_parts and not prefixed:
                found.append(f"{module}: table {table!r} is declared by Parts and is not named {_PREFIX}*")
            elif not in_parts and prefixed:
                found.append(f"{module}: table {table!r} carries Parts' prefix and is declared outside app/parts")
    return found


def _tables() -> list[tuple[str, tuple[str, ...]]]:
    import app.model_registry  # noqa: F401 — maps every context's models
    from app.db import Base

    mapped: dict[str, list[str]] = {}
    for mapper in Base.registry.mappers:
        mapped.setdefault(mapper.local_table.name, []).append(mapper.class_.__module__)
    return [(name, tuple(sorted(mapped.get(name, ())))) for name in Base.metadata.tables]


def test_parts_tables_carry_the_prefix_and_nobody_else_does():
    tables = _tables()
    assert len(tables) > 100, "the model registry mapped almost nothing"

    found = misplaced(tables)

    assert not found, (
        "What lives in parts and what in aftersales (ADR-257): a table of Parts is named parts_*, "
        "and only Parts declares one.\n" + "\n".join(found)
    )


def test_a_table_on_the_wrong_side_would_fail():
    found = misplaced(
        [
            ("parts_article", ("app.parts.models.article",)),
            ("article_price", ("app.parts.models.article",)),
            ("service_order_position", ("app.aftersales.models.service_order",)),
            ("parts_hold", ("app.aftersales.models.holds",)),
            # A plain Table on the shared metadata, declared by whoever: no class of Parts maps it.
            ("parts_hold_probe", ()),
            ("stock_item", ("app.inventory.models.stock_item",)),
            ("some_association", ()),
        ]
    )

    assert found == [
        "app.parts.models.article: table 'article_price' is declared by Parts and is not named parts_*",
        "app.aftersales.models.holds: table 'parts_hold' carries Parts' prefix and is declared outside app/parts",
        "table 'parts_hold_probe' carries Parts' prefix and no class of app/parts maps it",
    ]
