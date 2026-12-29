"""KAN-1435: a Betrieb's own deductions for valuations

`valuation_deduction_preset`: the names, and where the Betrieb wants one the amounts, it offers while a
car is valued. New and empty: Nexotec ships no row. Downgrade drops the table with what was entered.

Revision ID: a7c2e94f16d8
Revises: 3e9a5c71b2d4
Create Date: 2026-12-29 01:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

import app.core.types
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a7c2e94f16d8"
down_revision: str | Sequence[str] | None = "3e9a5c71b2d4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "valuation_deduction_preset",
        sa.Column("label", sa.String(length=200), nullable=False),
        sa.Column("amount", sa.DECIMAL(precision=12, scale=2), nullable=True),
        sa.Column("sort_index", sa.Integer(), nullable=False),
        sa.Column("id", app.core.types.GUID(), nullable=False),
        sa.Column("tenant_id", app.core.types.GUID(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", app.core.types.UTCDateTime(), nullable=False),
        sa.Column("updated_at", app.core.types.UTCDateTime(), nullable=False),
        sa.Column("created_by", app.core.types.GUID(), nullable=True),
        sa.Column("updated_by", app.core.types.GUID(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_valuation_deduction_preset_tenant_id"), "valuation_deduction_preset", ["tenant_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_valuation_deduction_preset_tenant_id"), table_name="valuation_deduction_preset")
    op.drop_table("valuation_deduction_preset")
