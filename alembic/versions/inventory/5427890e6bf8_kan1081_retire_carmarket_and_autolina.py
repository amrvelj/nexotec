"""Carmarket and Autolina retired: their listings go, the channel is AutoScout24 alone (KAN-1081)

KAN-72 (Wont Do, 2026-11-15) made AutoScout24 the one marketplace and KAN-949
took the two struck channels off the Publikation tab; this removes them from
the API's channel enum. Rows of either channel could no longer be read, so:

1. every `stock_item_publishing` row of `carmarket` or `autolina` is written
   to the audit log (`entity_type` `stock_item_publishing`, action
   `channel_retired`, no actor: a system write, the row as it was in
   `before`) and deleted. Neither channel ever had a connection (no
   `IntegrationProvider` row was seeded for them), so no feed ever left for
   them and the marketplace holds nothing to withdraw. Staging held 6 such
   rows, none published (counted 2026-12-08);
2. every `inventory_marketplace_feed_due` row of the two channels is deleted
   (staging held none) — a due feed for a channel nobody sells;
3. the two `channel` CHECK constraints (`ck_<table>_channel_enum`, KAN-175)
   allow `autoscout24` only.

Offline (`--sql`): the data step reads rows and needs a live database
(`migrations.md`), so the rendered SQL carries a comment in its place; on a
database still holding such rows the narrowed CHECK then fails loudly instead
of deleting a listing unaudited.

An outbox message written before this for either channel is skipped by the
inventory consumers (logged), never a dead letter; staging held none
(counted 2026-12-08).

**Downgrade** restores the three-value constraints. The deleted rows stay
deleted; their audit rows hold what they were.

Revision ID: 5427890e6bf8
Revises: f3752ef1dd9c
Create Date: 2026-12-08 14:30:00.000000

"""

import json
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op
from app.core.uuid7 import uuid7

# revision identifiers, used by Alembic.
revision: str = "5427890e6bf8"
down_revision: str | Sequence[str] | None = "f3752ef1dd9c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RETIRED = ("carmarket", "autolina")
_TABLES = ("stock_item_publishing", "inventory_marketplace_feed_due")
_ACTION = "channel_retired"
_REASON = "KAN-1081: Carmarket and Autolina retired (KAN-72 made AutoScout24 the one marketplace)."
# The row as it was, minus the free texts' bulk: what identifies it and what it said about the marketplace.
_SNAPSHOT_COLUMNS = (
    "stock_item_id",
    "channel",
    "state",
    "transmission_status",
    "at_marketplace",
    "last_published_at",
    "zusatztitel",
)


def _constraint(table: str) -> str:
    return f"ck_{table}_channel_enum"


def _replace_check(table: str, values: Sequence[str]) -> None:
    allowed = ", ".join(f"'{value}'" for value in values)
    op.drop_constraint(_constraint(table), table, type_="check")
    op.create_check_constraint(_constraint(table), table, f'"channel" IN ({allowed})')


def retire(conn: sa.engine.Connection) -> int:
    """Audits and deletes the retired channels' rows; returns how many listings went."""

    columns = ", ".join(f'"{name}"' for name in ("id", "tenant_id", *_SNAPSHOT_COLUMNS))
    rows = conn.execute(
        sa.text(f"SELECT {columns} FROM stock_item_publishing WHERE channel IN :retired ORDER BY id").bindparams(
            sa.bindparam("retired", expanding=True)
        ),
        {"retired": list(RETIRED)},
    ).mappings().all()
    audit = sa.text(
        "INSERT INTO audit_event (id, entity_type, entity_id, tenant_id, action, actor_id,"
        " before, after, reason, created_at)"
        " VALUES (:id, 'stock_item_publishing', :entity_id, :tenant_id, :action, NULL,"
        " CAST(:before AS JSON), NULL, :reason, now())"
    )
    for row in rows:
        before = {name: (None if row[name] is None else str(row[name]) if not isinstance(row[name], bool) else row[name])
                  for name in _SNAPSHOT_COLUMNS}
        conn.execute(
            audit,
            {
                "id": uuid7(),
                "entity_id": row["id"],
                "tenant_id": row["tenant_id"],
                "action": _ACTION,
                "before": json.dumps(before),
                "reason": _REASON,
            },
        )
    for table in _TABLES:
        conn.execute(
            sa.text(f"DELETE FROM {table} WHERE channel IN :retired").bindparams(sa.bindparam("retired", expanding=True)),
            {"retired": list(RETIRED)},
        )
    return len(rows)


def upgrade() -> None:
    # `as_sql` is offline mode (`--sql`), read from the migration context so a test can run this too.
    if op.get_context().as_sql:
        op.execute(
            "-- KAN-1081 data step skipped: it reads rows and needs a live database "
            "(Carmarket and Autolina listings are audited, then deleted)"
        )
    else:
        retired = retire(op.get_bind())
        print(f"KAN-1081: {retired} Carmarket or Autolina listing(s) audited and deleted")
    for table in _TABLES:
        _replace_check(table, ("autoscout24",))


def downgrade() -> None:
    for table in _TABLES:
        _replace_check(table, ("autoscout24", *RETIRED))
