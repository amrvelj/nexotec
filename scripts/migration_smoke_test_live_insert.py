"""One ORM-mapped row, written with only the columns the live table has
(KAN-697, CI only). Shared by the migration smoke test's helpers that seed a
table on main's schema before this branch's migrations apply: this branch's
ORM class may already map a column main's table lacks (the trap described in
`scripts/seed_migration_smoke_test.py`'s docstring), so the live table is
reflected and only its columns are named. A column `values` leaves out takes
the class's Python-side default; an enum is stored as its `.value`.

It imports no bounded context and never commits — the seed's one commit does.
"""

import enum

import sqlalchemy as sa
from sqlalchemy.orm import Session


def insert_live_columns(db: Session, model: type, values: dict[str, object]) -> None:
    mapped = model.__table__  # type: ignore[attr-defined]
    live = sa.Table(mapped.name, sa.MetaData(), autoload_with=db.get_bind())
    row: dict[str, object] = {}
    for column in mapped.columns:
        if column.name not in live.c:
            continue
        if column.name in values:
            value = values[column.name]
        elif column.default is not None and (column.default.is_scalar or column.default.is_callable):
            value = column.default.arg(None) if column.default.is_callable else column.default.arg
        else:
            continue
        row[column.name] = value.value if isinstance(value, enum.Enum) else value
    db.execute(live.insert().values(row))
