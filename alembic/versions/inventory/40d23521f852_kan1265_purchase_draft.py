"""stock_item_purchase_draft — a car's purchase left with «Später weitermachen» (KAN-1265 PR 13a)

A new table beside `stock_item`, one row per car at most, with its own
version (Anto, 26.12.2026, rulings oo, pp). No existing row is touched, so
nothing is backfilled and it renders under `--sql` too.

Revision ID: 40d23521f852
Revises: 4c7f1e92ab38
Create Date: 2026-12-26 13:26:00.623035

"""

from collections.abc import Sequence

import sqlalchemy as sa

import app.core.types
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "40d23521f852"
down_revision: str | Sequence[str] | None = "4c7f1e92ab38"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "stock_item_purchase_draft",
        sa.Column(
            "tenant_id",
            app.core.types.GUID(),
            nullable=False,
            comment="Owned by the platform context (Dealership.id). No DB-level FK.",
        ),
        sa.Column("stock_item_id", app.core.types.GUID(), nullable=False),
        sa.Column("removed_at", app.core.types.UTCDateTime(timezone=True), nullable=True),
        sa.Column("started_at", app.core.types.UTCDateTime(timezone=True), nullable=False),
        sa.Column(
            "started_by",
            app.core.types.GUID(),
            nullable=True,
            comment="Owned by the platform context (User.id). No DB-level FK.",
        ),
        sa.Column("started_by_label", sa.String(length=200), nullable=True),
        sa.Column(
            "supplier_contact_id",
            app.core.types.GUID(),
            nullable=True,
            comment="Owned by the contact context (Contact.id). No DB-level FK.",
        ),
        sa.Column("supplier_is_vat_registered", sa.Boolean(), nullable=True),
        sa.Column("purchase_price", sa.DECIMAL(precision=12, scale=2), nullable=True),
        sa.Column("purchase_date", sa.Date(), nullable=True),
        sa.Column("purchase_invoice_ref", sa.String(length=120), nullable=True),
        sa.Column("additional_costs", sa.DECIMAL(precision=12, scale=2), nullable=True),
        sa.Column("vin", sa.String(length=17), nullable=True),
        sa.Column("odometer_km", sa.Integer(), nullable=True),
        sa.Column("key_count", sa.SmallInteger(), nullable=True),
        sa.Column("tyres", sa.String(length=24), nullable=True),
        sa.Column("take_over_condition", sa.Text(), nullable=True),
        sa.Column("id", app.core.types.GUID(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", app.core.types.UTCDateTime(timezone=True), nullable=False),
        sa.Column("updated_at", app.core.types.UTCDateTime(timezone=True), nullable=False),
        sa.Column("created_by", app.core.types.GUID(), nullable=True),
        sa.Column("updated_by", app.core.types.GUID(), nullable=True),
        sa.CheckConstraint(
            "tyres IN ('summer_mounted', 'summer_and_winter', 'winter_mounted')",
            name="ck_stock_item_purchase_draft_tyres_enum",
        ),
        sa.ForeignKeyConstraint(
            ["stock_item_id"],
            ["stock_item.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("stock_item_id", name="uq_stock_item_purchase_draft_stock_item_id"),
    )
    op.create_index(
        op.f("ix_stock_item_purchase_draft_tenant_id"), "stock_item_purchase_draft", ["tenant_id"], unique=False
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f("ix_stock_item_purchase_draft_tenant_id"), table_name="stock_item_purchase_draft")
    op.drop_table("stock_item_purchase_draft")
