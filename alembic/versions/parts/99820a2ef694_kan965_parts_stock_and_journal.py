"""KAN-965 PR-1: the shelf — one stock row per stock article and location, and its journal

Aftersales build slice 2, sections 3.4 and 3.11; checks 202, 203, 206; ADR-274 (1)–(3), ADR-276,
ADR-363.

`parts_stock` holds on hand, the running average (Numeric(20,10), ADR-260 (6)) and the exact value
per stock article and Parts location; every change of the shelf locks it first.
`parts_stock_movement` is its journal, append-only at the database (the refusal trigger of
ADR-276). No data step: nothing is on a shelf before this revision. Downgrade drops both tables,
and with them any shelf a later revision recorded — run it only where none exists.

Revision ID: 99820a2ef694
Revises: 9d4f1b7e2c63
Create Date: 2026-12-13 14:11:34.267062

"""

from collections.abc import Sequence

import sqlalchemy as sa

import app.core.types
from alembic import op
from app.core.append_only import allow_changes, refuse_changes

revision: str = "99820a2ef694"
down_revision: str | Sequence[str] | None = "9d4f1b7e2c63"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "parts_stock",
        sa.Column("article_id", app.core.types.GUID(), nullable=False),
        sa.Column("parts_location_id", app.core.types.GUID(), nullable=False),
        sa.Column("on_hand", sa.Numeric(precision=12, scale=3), nullable=False),
        sa.Column("average", sa.Numeric(precision=20, scale=10), nullable=True),
        sa.Column("value", sa.Numeric(precision=32, scale=13), nullable=False),
        sa.Column("last_sequence", sa.Integer(), nullable=False),
        sa.Column("id", app.core.types.GUID(), nullable=False),
        sa.Column(
            "tenant_id",
            app.core.types.GUID(),
            nullable=False,
            comment="Owned by the platform context (Dealership.id). No DB-level FK.",
        ),
        sa.Column("created_at", app.core.types.UTCDateTime(timezone=True), nullable=False),
        sa.Column("updated_at", app.core.types.UTCDateTime(timezone=True), nullable=False),
        sa.Column("created_by", app.core.types.GUID(), nullable=True),
        sa.Column("updated_by", app.core.types.GUID(), nullable=True),
        sa.CheckConstraint("average IS NOT NULL OR value = 0", name="ck_parts_stock_value_needs_average"),
        sa.CheckConstraint("average IS NULL OR average >= 0", name="ck_parts_stock_average"),
        sa.CheckConstraint("last_sequence >= 0", name="ck_parts_stock_last_sequence"),
        sa.ForeignKeyConstraint(
            ["article_id", "tenant_id"],
            ["parts_article.id", "parts_article.tenant_id"],
            name="fk_parts_stock_article",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["parts_location_id", "tenant_id"],
            ["parts_location.id", "parts_location.tenant_id"],
            name="fk_parts_stock_location",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("article_id", "parts_location_id", name="uq_parts_stock_article_location"),
        sa.UniqueConstraint("id", "tenant_id", name="uq_parts_stock_id_tenant_id"),
    )
    op.create_index(op.f("ix_parts_stock_article_id"), "parts_stock", ["article_id"], unique=False)
    op.create_index(op.f("ix_parts_stock_parts_location_id"), "parts_stock", ["parts_location_id"], unique=False)
    op.create_index(op.f("ix_parts_stock_tenant_id"), "parts_stock", ["tenant_id"], unique=False)
    op.create_table(
        "parts_stock_movement",
        sa.Column("stock_id", app.core.types.GUID(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=12, scale=3), nullable=False),
        sa.Column("unit_value", sa.Numeric(precision=20, scale=10), nullable=True),
        sa.Column("value", sa.Numeric(precision=32, scale=13), nullable=False),
        sa.Column("on_hand_after", sa.Numeric(precision=12, scale=3), nullable=False),
        sa.Column("average_after", sa.Numeric(precision=20, scale=10), nullable=True),
        sa.Column("value_after", sa.Numeric(precision=32, scale=13), nullable=False),
        sa.Column("cost_missing", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("difference_reason", sa.String(length=32), nullable=True),
        sa.Column("caused_by_id", app.core.types.GUID(), nullable=True),
        sa.Column("reverses_id", app.core.types.GUID(), nullable=True),
        sa.Column("purchase_order_line_id", app.core.types.GUID(), nullable=True),
        sa.Column(
            "purpose_reference",
            app.core.types.GUID(),
            nullable=True,
            comment="Owned by the aftersales context (the order's position id), opaque to Parts. No DB-level FK.",
        ),
        sa.Column("order_number", sa.String(length=32), nullable=True),
        sa.Column(
            "actor_id",
            app.core.types.GUID(),
            nullable=True,
            comment="Owned by the platform context (User.id). No DB-level FK.",
        ),
        sa.Column("actor_label", sa.String(length=200), nullable=True),
        sa.Column("recorded_at", app.core.types.UTCDateTime(timezone=True), nullable=False),
        sa.Column("id", app.core.types.GUID(), nullable=False),
        sa.Column(
            "tenant_id",
            app.core.types.GUID(),
            nullable=False,
            comment="Owned by the platform context (Dealership.id). No DB-level FK.",
        ),
        sa.CheckConstraint(
            "(kind = 'booking_taken_back') = (reverses_id IS NOT NULL)", name="ck_parts_stock_movement_reverses"
        ),
        sa.CheckConstraint(
            "cost_missing = false OR (kind = 'booked_out' AND unit_value = 0)",
            name="ck_parts_stock_movement_cost_missing",
        ),
        sa.CheckConstraint(
            "(kind = 'received') = (purchase_order_line_id IS NOT NULL)",
            name="ck_parts_stock_movement_purchase_order_line",
        ),
        sa.CheckConstraint(
            "(kind = 'value_difference') = (caused_by_id IS NOT NULL)", name="ck_parts_stock_movement_caused_by"
        ),
        sa.CheckConstraint(
            "(kind = 'value_difference') = (difference_reason IS NOT NULL)",
            name="ck_parts_stock_movement_difference_reason",
        ),
        sa.CheckConstraint(
            "(kind = 'value_difference') = (quantity = 0)", name="ck_parts_stock_movement_quantity_kind"
        ),
        sa.CheckConstraint(
            "(kind = 'value_difference') = (unit_value IS NULL)", name="ck_parts_stock_movement_unit_value_kind"
        ),
        sa.CheckConstraint(
            "(kind IN ('booked_out', 'booking_taken_back')) = (purpose_reference IS NOT NULL)",
            name="ck_parts_stock_movement_purpose",
        ),
        sa.CheckConstraint(
            "difference_reason IN ('inflow_below_zero')", name="ck_parts_stock_movement_difference_reason_enum"
        ),
        sa.CheckConstraint("kind <> 'booked_out' OR quantity < 0", name="ck_parts_stock_movement_outflow"),
        sa.CheckConstraint(
            "kind IN ('received', 'booked_out', 'booking_taken_back', 'value_difference')",
            name="ck_parts_stock_movement_kind_enum",
        ),
        sa.CheckConstraint(
            "kind NOT IN ('received', 'booking_taken_back') OR quantity > 0", name="ck_parts_stock_movement_inflow"
        ),
        sa.CheckConstraint("average_after IS NULL OR average_after >= 0", name="ck_parts_stock_movement_average_after"),
        sa.CheckConstraint(
            "order_number IS NULL OR purpose_reference IS NOT NULL", name="ck_parts_stock_movement_order"
        ),
        sa.CheckConstraint("sequence >= 1", name="ck_parts_stock_movement_sequence"),
        sa.CheckConstraint("unit_value IS NULL OR unit_value >= 0", name="ck_parts_stock_movement_unit_value"),
        sa.ForeignKeyConstraint(
            ["caused_by_id", "tenant_id"],
            ["parts_stock_movement.id", "parts_stock_movement.tenant_id"],
            name="fk_parts_stock_movement_caused_by",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["purchase_order_line_id", "tenant_id"],
            ["parts_purchase_order_line.id", "parts_purchase_order_line.tenant_id"],
            name="fk_parts_stock_movement_purchase_order_line",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["reverses_id", "tenant_id"],
            ["parts_stock_movement.id", "parts_stock_movement.tenant_id"],
            name="fk_parts_stock_movement_reverses",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["stock_id", "tenant_id"],
            ["parts_stock.id", "parts_stock.tenant_id"],
            name="fk_parts_stock_movement_stock",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("id", "tenant_id", name="uq_parts_stock_movement_id_tenant_id"),
        sa.UniqueConstraint("stock_id", "sequence", name="uq_parts_stock_movement_stock_sequence"),
    )
    op.create_index(
        op.f("ix_parts_stock_movement_caused_by_id"), "parts_stock_movement", ["caused_by_id"], unique=False
    )
    op.create_index(
        op.f("ix_parts_stock_movement_purchase_order_line_id"),
        "parts_stock_movement",
        ["purchase_order_line_id"],
        unique=False,
    )
    op.create_index(op.f("ix_parts_stock_movement_reverses_id"), "parts_stock_movement", ["reverses_id"], unique=False)
    op.create_index(op.f("ix_parts_stock_movement_stock_id"), "parts_stock_movement", ["stock_id"], unique=False)
    op.create_index(op.f("ix_parts_stock_movement_tenant_id"), "parts_stock_movement", ["tenant_id"], unique=False)
    refuse_changes(op.get_bind(), "parts_stock_movement")


def downgrade() -> None:
    allow_changes(op.get_bind(), "parts_stock_movement")
    op.drop_index(op.f("ix_parts_stock_movement_tenant_id"), table_name="parts_stock_movement")
    op.drop_index(op.f("ix_parts_stock_movement_stock_id"), table_name="parts_stock_movement")
    op.drop_index(op.f("ix_parts_stock_movement_reverses_id"), table_name="parts_stock_movement")
    op.drop_index(op.f("ix_parts_stock_movement_purchase_order_line_id"), table_name="parts_stock_movement")
    op.drop_index(op.f("ix_parts_stock_movement_caused_by_id"), table_name="parts_stock_movement")
    op.drop_table("parts_stock_movement")
    op.drop_index(op.f("ix_parts_stock_tenant_id"), table_name="parts_stock")
    op.drop_index(op.f("ix_parts_stock_parts_location_id"), table_name="parts_stock")
    op.drop_index(op.f("ix_parts_stock_article_id"), table_name="parts_stock")
    op.drop_table("parts_stock")
