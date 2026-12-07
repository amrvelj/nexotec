"""inventory_marketplace_feed_due — a feed waits for the edits to go quiet (KAN-1032, ADR-307)

A published car's change consumers (`listing_changed`, `commercial_changed`)
record here that the (Betrieb, channel) feed is due, instead of sending the
full AutoScout24 delivery once per fact; the worker's pass sends it after
30 s of quiet, at most 5 minutes after the first change. Schema only: one new
empty table, no data moved, so it renders under `--sql` too.

Revision ID: f3752ef1dd9c
Revises: 5080210c58cf
Create Date: 2026-12-07 17:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f3752ef1dd9c"
down_revision: str | Sequence[str] | None = "5080210c58cf"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "inventory_marketplace_feed_due",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("channel", sa.String(length=16), nullable=False),
        sa.Column("first_change_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_change_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("changes", sa.BigInteger(), nullable=False),
        sa.Column("claimed_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "\"channel\" IN ('autoscout24', 'carmarket', 'autolina')",
            name="ck_inventory_marketplace_feed_due_channel_enum",
        ),
        sa.UniqueConstraint("tenant_id", "channel", name="uq_inventory_marketplace_feed_due_tenant_id_channel"),
    )
    op.create_index("ix_inventory_marketplace_feed_due_tenant_id", "inventory_marketplace_feed_due", ["tenant_id"])


def downgrade() -> None:
    op.drop_index("ix_inventory_marketplace_feed_due_tenant_id", table_name="inventory_marketplace_feed_due")
    op.drop_table("inventory_marketplace_feed_due")
