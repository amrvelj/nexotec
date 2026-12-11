"""A contract counts its reopens; the deal row knows a contract's signature (KAN-928)

Anto, 2026-12-11, option 1: «Wieder öffnen» brings a contract cancelled
before signing back to pending.

1. `sales_contract.reopen_count` counts how often; every `sales.contract.*`
   fact carries it (`reopenCount`), so Stock's order-free projection tells
   the contract's second life from its first. Existing rows start at 0: no
   contract has been reopened before this revision.
2. `sales_deal.contract_signed_at` copies a contract row's `signed_at`, so
   the Sales list's row menu disables «Wieder öffnen» on a contract signed
   and then cancelled, with its reason, as the contract's page does
   (ADR-061). Backfill: every deal row naming a contract takes that
   contract's `signed_at` (same context; writes no outbox rows;
   re-runnable). Guarded for offline mode: the backfill reads rows.

Downgrade drops both columns.

Revision ID: c3799b2753db
Revises: 32772ac3686d
Create Date: 2026-12-11 08:42:53.814662

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import context, op

revision: str = "c3799b2753db"
down_revision: str | Sequence[str] | None = "32772ac3686d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_BACKFILL = sa.text(
    "UPDATE sales_deal d SET contract_signed_at = c.signed_at "
    "FROM sales_contract c "
    "WHERE d.contract_id = c.id AND d.tenant_id = c.tenant_id AND c.signed_at IS NOT NULL "
    "AND d.contract_signed_at IS NULL"
)


def upgrade() -> None:
    op.add_column("sales_contract", sa.Column("reopen_count", sa.Integer(), server_default="0", nullable=False))
    op.add_column("sales_deal", sa.Column("contract_signed_at", sa.DateTime(timezone=True), nullable=True))
    if context.is_offline_mode():
        op.execute("-- sales_deal.contract_signed_at backfill skipped: it reads rows and needs a live database")
        return
    op.get_bind().execute(_BACKFILL)


def downgrade() -> None:
    op.drop_column("sales_deal", "contract_signed_at")
    op.drop_column("sales_contract", "reopen_count")
