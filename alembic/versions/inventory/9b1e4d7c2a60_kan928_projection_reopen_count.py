"""Stock's contract records learn a contract's reopens (KAN-928)

A contract cancelled before signing can be reopened (Sales'
`sales.contract.reopened`, `reopenCount`). Stock's projection
(`inventory_sales_contract`) and its record of cancellations
(`inventory_cancelled_contract`) keep the count of the life they state, so a
fact of the contract's later life is not swallowed by «cancelled is final».
Existing rows start at 0: no contract has been reopened before this revision.

Revision ID: 9b1e4d7c2a60
Revises: 5427890e6bf8
Create Date: 2026-12-11 08:45:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "9b1e4d7c2a60"
down_revision: str | Sequence[str] | None = "5427890e6bf8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "inventory_sales_contract", sa.Column("reopen_count", sa.Integer(), server_default="0", nullable=False)
    )
    op.add_column(
        "inventory_cancelled_contract", sa.Column("reopen_count", sa.Integer(), server_default="0", nullable=False)
    )


def downgrade() -> None:
    op.drop_column("inventory_cancelled_contract", "reopen_count")
    op.drop_column("inventory_sales_contract", "reopen_count")
