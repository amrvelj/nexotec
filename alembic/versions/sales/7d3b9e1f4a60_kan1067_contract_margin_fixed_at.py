"""sales_contract.margin_fixed_at: the margin is fixed at «Rechnung anfordern» (KAN-1067, ADR-NEW-1067)

Anto, 2026-12-15, option 1: a confirmed contract's margin follows the car's cost (purchase and
Nebenkosten) until the invoice is requested, and is fixed from then on. This column says when.

Every contract whose invoice was already requested is fixed since then: its figure stands, whatever
is booked on the car later. One whose margin was never known stays empty here; it is filled with the
cost of that moment by `scripts/backfill_open_deal_margins.py`.

A contract signed before this migration that has a figure is fixed since its signature: confirmed
contracts keep their stored figure (Anto, 24.12.2026, KAN-1327; ADR-041), which the formula before
KAN-1327 worked out, so no later cost may rewrite it by the new one. A signed contract without a
figure is left to follow its car's cost. The UPDATE reads no row into Python, so it renders offline too.

Downgrade drops the column.

Revision ID: 7d3b9e1f4a60
Revises: f1c77774552b
Create Date: 2026-12-25 18:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

import app.core.types
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "7d3b9e1f4a60"
down_revision: str | Sequence[str] | None = "f1c77774552b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_BACKFILL = sa.text(
    "UPDATE sales_contract SET margin_fixed_at = COALESCE(invoice_requested_at, signed_at, updated_at) "
    "WHERE margin_fixed_at IS NULL AND (invoice_requested_at IS NOT NULL "
    "OR (status IN ('confirmed', 'invoiced') AND cost_basis IS NOT NULL))"
)


def upgrade() -> None:
    op.add_column("sales_contract", sa.Column("margin_fixed_at", app.core.types.UTCDateTime(timezone=True), nullable=True))
    op.execute(_BACKFILL)


def downgrade() -> None:
    op.drop_column("sales_contract", "margin_fixed_at")
