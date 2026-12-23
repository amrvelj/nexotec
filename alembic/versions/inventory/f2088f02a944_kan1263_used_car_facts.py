"""The used car's facts on the stock item (KAN-1263)

Four facts a Betrieb keeps about a used car it holds (Anto, 22.12.2026):
«Letzte MFK» (`last_mfk_date`), «Vorbesitzer» (`previous_owner_count`),
«Serviceheft lückenlos» (`service_book_complete`, null = unknown) and
«Interne Bemerkung» (`internal_note`). All nullable, no default and no
backfill: an existing car has none of them recorded.

Revision ID: f2088f02a944
Revises: 9b1e4d7c2a60
Create Date: 2026-12-22 20:51:25.416127

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f2088f02a944"
down_revision: str | Sequence[str] | None = "9b1e4d7c2a60"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("stock_item", sa.Column("last_mfk_date", sa.Date(), nullable=True))
    op.add_column("stock_item", sa.Column("previous_owner_count", sa.Integer(), nullable=True))
    op.add_column("stock_item", sa.Column("service_book_complete", sa.Boolean(), nullable=True))
    op.add_column("stock_item", sa.Column("internal_note", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("stock_item", "internal_note")
    op.drop_column("stock_item", "service_book_complete")
    op.drop_column("stock_item", "previous_owner_count")
    op.drop_column("stock_item", "last_mfk_date")
