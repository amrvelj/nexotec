"""ADR-271 (KAN-928 PR-2): Stock's published `inventory.stock_item.commercial_changed`
rows are its history of a car's commercial changes. `inventory.public.commercial_changes_since`
reads them back when a cancelled offer is reopened, however long it sat closed. A prune of
the outbox would silently stop that flag for options, colour, odometer and configuration
(only the price comparison would remain). ADR-271 rules only that THOSE rows are kept; how
long other outbox rows are kept is a retention question (Anto's), not ruled here. Today nothing
deletes outbox rows, so this is a tripwire: a prune added later fails here until it is shown to
keep `inventory.stock_item.commercial_changed` (or Stock keeps its own last-change record) and
this check is narrowed to match."""

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
_DELETE_ORM = re.compile(r"delete\(\s*OutboxMessage\b")
_DELETE_SQL = re.compile(r"DELETE\s+FROM\s+\"?outbox_message\b", re.IGNORECASE)
_QUERY_DELETE = re.compile(r"query\(\s*OutboxMessage\s*\)[^\n]*\.delete\(")
_TRUNCATE = re.compile(r"TRUNCATE[^\n;]*\boutbox_message\b", re.IGNORECASE)
_TABLE_DELETE = re.compile(r"OutboxMessage\.__table__\.delete\(")


def _sources():
    for top in ("app", "scripts", "alembic"):
        yield from (ROOT / top).rglob("*.py")


def test_nothing_deletes_outbox_rows():
    offenders = []
    for path in _sources():
        text = path.read_text(encoding="utf-8")
        for pattern in (_DELETE_ORM, _DELETE_SQL, _QUERY_DELETE, _TRUNCATE, _TABLE_DELETE):
            for match in pattern.finditer(text):
                line = text.count("\n", 0, match.start()) + 1
                offenders.append(f"{path.relative_to(ROOT)}:{line}")
    assert offenders == [], (
        "Outbox rows are deleted here. Stock's commercial_changed rows are read back as history "
        f"(ADR-271): show the prune keeps them, then narrow this check: {offenders}"
    )


def test_the_check_sees_a_prune():
    sample = "db.execute(delete(OutboxMessage).where(OutboxMessage.status == 'published'))"
    assert _DELETE_ORM.search(sample)
    assert _DELETE_SQL.search("DELETE FROM outbox_message WHERE published_at < now()")
    assert _QUERY_DELETE.search("db.query(OutboxMessage).filter(x).delete()")
    assert _TRUNCATE.search("TRUNCATE TABLE outbox_message")
    assert _TABLE_DELETE.search("db.execute(OutboxMessage.__table__.delete().where(x))")
