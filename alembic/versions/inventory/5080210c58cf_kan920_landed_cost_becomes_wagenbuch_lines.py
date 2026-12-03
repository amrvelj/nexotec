"""KAN-920 (ADR-PH920): the stock item's landed-cost figure becomes a Wagenbuch line

Anto, 2026-12-03, Q2 = B: the margin's cost basis is the Einstandspreis plus
every Wagenbuch `landed_cost` line, net of the fiktiver Vorsteuerabzug; the
stock item's single `landed_cost` figure retires. Before this, that figure
held the whole acquisition cost (purchase price included) and, when set, was
the basis on its own.

So that no margin changes for data already entered, every item with a figure
gets one `landed_cost` line for what the figure added to the purchase price —
`landed_cost − coalesce(purchase_price, 0)`, whatever its sign — tagged
automatic and keyed `purchase:kan920-landed-cost:<item id>` (a purchase key,
so «Einkauf stornieren» reverses it with the booking, as it cleared the
figure). A difference of zero books nothing. Dated the purchase date's start
in Switzerland (the booking's own date), else the migration's run. Then the
column is dropped.

Downgrade restores the figure — purchase price (0 when none) plus the line —
on every item whose migrated line was not reversed (a storno reversed it, as it
cleared the figure before), and deletes those lines and their counter-entries.
A `landed_cost` line booked after the upgrade (the purchase dialog's
«Nebenkosten», or by hand) stays a Wagenbuch line: the old model had no
place for it in the margin.

Revision ID: 5080210c58cf
Revises: f3dee38222c5
Create Date: 2026-12-03 10:00:00.000000

"""

import datetime as dt
from collections.abc import Sequence

import sqlalchemy as sa

import app.core.types
from alembic import context, op
from app.core.uuid7 import uuid7

# revision identifiers, used by Alembic.
revision: str = "5080210c58cf"
down_revision: str | Sequence[str] | None = "f3dee38222c5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SOURCE_REF_PREFIX = "purchase:kan920-landed-cost:"
_SWISS_TIMEZONE = "Europe/Zurich"


def move_landed_cost_to_wagenbuch(bind: sa.engine.Connection) -> int:
    """One `landed_cost` line per item whose figure differs from its purchase
    price; the number written. Idempotent by the line's key."""

    rows = bind.execute(
        sa.text(
            "SELECT s.id, s.tenant_id, s.landed_cost - COALESCE(s.purchase_price, 0) AS amount,"
            " CASE WHEN s.purchase_date IS NULL THEN NULL"
            f" ELSE (s.purchase_date::timestamp AT TIME ZONE '{_SWISS_TIMEZONE}') END AS occurred_at"
            " FROM stock_item s"
            " WHERE s.landed_cost IS NOT NULL AND s.landed_cost <> COALESCE(s.purchase_price, 0)"
            " AND NOT EXISTS (SELECT 1 FROM stock_item_ledger l WHERE l.tenant_id = s.tenant_id"
            f" AND l.source_ref = '{SOURCE_REF_PREFIX}' || s.id::text)"
            " ORDER BY s.id"
        ).columns(
            sa.column("id", app.core.types.GUID()),
            sa.column("tenant_id", app.core.types.GUID()),
            sa.column("amount", sa.Numeric(12, 2)),
            sa.column("occurred_at", app.core.types.UTCDateTime()),
        )
    ).fetchall()
    if not rows:
        return 0
    insert = sa.text(
        "INSERT INTO stock_item_ledger"
        " (id, tenant_id, stock_item_id, category, direction, amount, occurred_at, source_ref, is_auto,"
        " created_at, created_by)"
        " VALUES (:id, :tenant_id, :stock_item_id, 'landed_cost', 'cost', :amount, :occurred_at, :source_ref,"
        " true, :now, NULL)"
    ).bindparams(
        sa.bindparam("id", type_=app.core.types.GUID()),
        sa.bindparam("tenant_id", type_=app.core.types.GUID()),
        sa.bindparam("stock_item_id", type_=app.core.types.GUID()),
        sa.bindparam("occurred_at", type_=app.core.types.UTCDateTime()),
        sa.bindparam("now", type_=app.core.types.UTCDateTime()),
    )
    now = dt.datetime.now(dt.UTC)
    bind.execute(
        insert,
        [
            {
                "id": uuid7(),
                "tenant_id": row.tenant_id,
                "stock_item_id": row.id,
                "amount": row.amount,
                "occurred_at": row.occurred_at or now,
                "source_ref": f"{SOURCE_REF_PREFIX}{row.id}",
                "now": now,
            }
            for row in rows
        ],
    )
    return len(rows)


def restore_landed_cost_figure(bind: sa.engine.Connection) -> None:
    """Downgrade's data step: the figure back on every item whose migrated
    line stands (not reversed), then the migrated lines and their
    counter-entries gone."""

    bind.execute(
        sa.text(
            "UPDATE stock_item s SET landed_cost = COALESCE(s.purchase_price, 0) + l.amount"
            " FROM stock_item_ledger l"
            " WHERE l.tenant_id = s.tenant_id AND l.stock_item_id = s.id"
            f" AND l.source_ref = '{SOURCE_REF_PREFIX}' || s.id::text"
            " AND NOT EXISTS (SELECT 1 FROM stock_item_ledger r WHERE r.tenant_id = l.tenant_id"
            " AND r.source_ref = 'storno:' || l.id::text)"
        )
    )
    bind.execute(
        sa.text(
            "DELETE FROM stock_item_ledger r USING stock_item_ledger l"
            " WHERE r.tenant_id = l.tenant_id AND r.source_ref = 'storno:' || l.id::text"
            f" AND l.source_ref LIKE '{SOURCE_REF_PREFIX}%'"
        )
    )
    bind.execute(sa.text(f"DELETE FROM stock_item_ledger WHERE source_ref LIKE '{SOURCE_REF_PREFIX}%'"))


def upgrade() -> None:
    if context.is_offline_mode():
        op.execute("-- move_landed_cost_to_wagenbuch skipped: it reads rows and needs a live database")
    else:
        move_landed_cost_to_wagenbuch(op.get_bind())
    op.drop_column("stock_item", "landed_cost")


def downgrade() -> None:
    op.add_column("stock_item", sa.Column("landed_cost", sa.DECIMAL(precision=12, scale=2), nullable=True))
    if context.is_offline_mode():
        op.execute("-- restore_landed_cost_figure skipped: it reads rows and needs a live database")
    else:
        restore_landed_cost_figure(op.get_bind())
