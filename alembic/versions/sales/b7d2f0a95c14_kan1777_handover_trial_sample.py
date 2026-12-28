"""KAN-1777: the handover trial's samples

`sales_handover_trial_sample`: per sample sent by the trial page, the hashes of its pieces and what
the phone reported, for seven days. No business data. The table goes with the ticket's last PR.

Downgrade drops the table.

Revision ID: b7d2f0a95c14
Revises: d5f2a8c03e71
Create Date: 2026-12-27 21:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

import app.core.types
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b7d2f0a95c14"
down_revision: str | Sequence[str] | None = "d5f2a8c03e71"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "sales_handover_trial_sample",
        sa.Column("report", sa.JSON(), nullable=False),
        sa.Column("pieces", sa.JSON(), nullable=False),
        sa.Column("received_at", app.core.types.UTCDateTime(), nullable=True),
        sa.Column("id", app.core.types.GUID(), nullable=False),
        sa.Column("tenant_id", app.core.types.GUID(), nullable=False),
        sa.Column("created_at", app.core.types.UTCDateTime(), nullable=False),
        sa.Column("updated_at", app.core.types.UTCDateTime(), nullable=False),
        sa.Column("created_by", app.core.types.GUID(), nullable=True),
        sa.Column("updated_by", app.core.types.GUID(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_sales_handover_trial_sample_tenant_id"), "sales_handover_trial_sample", ["tenant_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_sales_handover_trial_sample_tenant_id"), table_name="sales_handover_trial_sample")
    op.drop_table("sales_handover_trial_sample")
