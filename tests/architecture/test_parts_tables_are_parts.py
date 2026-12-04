"""KAN-963 (ADR-257; Aftersales build slice 2, section 10 «where the things live»): article,
article group, unit, the reason lists, the supplier's parts data, stock, movement, hold, purchase
order, delivery, return and the count belong to `parts`; the article position, the answer, the
limit, the part request and the events on the order belong to `aftersales`.

In the schema that reads: **every table of `app.parts` is named `parts_*`, and no other context
declares a `parts_*` table.** A hold or a purchase put into Aftersales' package, or an article
position put into Parts', fails here by its name — the one writer per fact (rule 1) made visible.

The test reads the mapped classes (`app.model_registry` imports every context's models) and judges
each by the package that declares it.
"""

from __future__ import annotations

from collections.abc import Iterable

_PREFIX = "parts_"
_PACKAGE = "app.parts."


def misplaced(tables: Iterable[tuple[str, str]]) -> list[str]:
    """`tables` is (declaring module, table name) for every mapped class."""

    found: list[str] = []
    for module, table in sorted(tables):
        in_parts = module.startswith(_PACKAGE)
        if in_parts and not table.startswith(_PREFIX):
            found.append(f"{module}: table {table!r} is declared by Parts and is not named {_PREFIX}*")
        elif not in_parts and table.startswith(_PREFIX):
            found.append(f"{module}: table {table!r} carries Parts' prefix and is declared outside app/parts")
    return found


def _mapped_tables() -> list[tuple[str, str]]:
    import app.model_registry  # noqa: F401 — maps every context's models
    from app.db import Base

    return [(mapper.class_.__module__, mapper.local_table.name) for mapper in Base.registry.mappers]


def test_parts_tables_carry_the_prefix_and_nobody_else_does():
    tables = _mapped_tables()
    assert len(tables) > 100, "the model registry mapped almost nothing"

    found = misplaced(tables)

    assert not found, (
        "What lives in parts and what in aftersales (ADR-257): a table of Parts is named parts_*, "
        "and only Parts declares one.\n" + "\n".join(found)
    )


def test_a_table_on_the_wrong_side_would_fail():
    found = misplaced(
        [
            ("app.parts.models.article", "parts_article"),
            ("app.parts.models.article", "article_price"),
            ("app.aftersales.models.service_order", "service_order_position"),
            ("app.aftersales.models.holds", "parts_hold"),
            ("app.inventory.models.stock_item", "stock_item"),
        ]
    )

    assert found == [
        "app.aftersales.models.holds: table 'parts_hold' carries Parts' prefix and is declared outside app/parts",
        "app.parts.models.article: table 'article_price' is declared by Parts and is not named parts_*",
    ]
