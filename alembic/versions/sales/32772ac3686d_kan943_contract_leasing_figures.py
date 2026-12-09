"""sales_contract carries the offer's three leasing figures (KAN-943)

An offer holds a leasing down payment, term and kilometres per year; a
contract made from it took only `financing = leasing`, so the contract the
customer signs had none of the three. These are the same three nullable
columns as on `sales_offer`, with the same names and types: `create_contract`
copies them, a pending contract edits them through the offer's own edit code
(ADR-083) and a confirmed one is frozen.

Backfill — pending contracts made from an offer only, and only while that
offer still has a leasing term and the contract still says `leasing`: such a
contract was made from those figures (an offer with a live contract is
read-only since KAN-408). Confirmed, cancelled and invoiced contracts are
signed or closed and get nothing (ADR-041's posture: what was signed is not
rewritten). Writes no outbox rows. Re-runnable: a contract that already holds
a figure is skipped. Guarded for offline mode: the backfill reads rows.

Downgrade drops the columns; a pending contract's own edits of them are lost.

Revision ID: 32772ac3686d
Revises: 06df210cf4dd
Create Date: 2026-12-09 09:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import context, op

# revision identifiers, used by Alembic.
revision: str = "32772ac3686d"
down_revision: str | Sequence[str] | None = "06df210cf4dd"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_BACKFILL = sa.text(
    "UPDATE sales_contract c SET leasing_down_payment = o.leasing_down_payment, "
    "leasing_term_months = o.leasing_term_months, leasing_km_per_year = o.leasing_km_per_year "
    "FROM sales_offer o "
    "WHERE o.id = c.offer_id AND o.tenant_id = c.tenant_id "
    "AND c.status = 'pending' AND c.financing = 'leasing' AND o.leasing_term_months IS NOT NULL "
    "AND c.leasing_down_payment IS NULL AND c.leasing_term_months IS NULL AND c.leasing_km_per_year IS NULL"
)


def backfill(conn: sa.engine.Connection) -> int:
    """Copies the offer's figures onto its pending leasing contracts; returns
    how many contracts took them."""

    return int(conn.execute(_BACKFILL).rowcount or 0)


def _backfill() -> None:
    if context.is_offline_mode():
        op.execute(
            "-- KAN-943 leasing figures backfill skipped: it reads rows and needs a live database. "
            "Pending leasing contracts made before this migration then show no leasing figures."
        )
        return
    copied = backfill(op.get_bind())
    print(f"KAN-943 backfill: {copied} pending contract(s) took their offer's leasing figures")


def upgrade() -> None:
    op.add_column("sales_contract", sa.Column("leasing_down_payment", sa.DECIMAL(precision=12, scale=2), nullable=True))
    op.add_column("sales_contract", sa.Column("leasing_term_months", sa.Integer(), nullable=True))
    op.add_column("sales_contract", sa.Column("leasing_km_per_year", sa.Integer(), nullable=True))
    _backfill()


def downgrade() -> None:
    op.drop_column("sales_contract", "leasing_km_per_year")
    op.drop_column("sales_contract", "leasing_term_months")
    op.drop_column("sales_contract", "leasing_down_payment")
