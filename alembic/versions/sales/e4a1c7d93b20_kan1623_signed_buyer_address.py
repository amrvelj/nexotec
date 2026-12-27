"""KAN-1623: the buyer's address a contract was signed with

`sales_contract_version` gains `buyer_address`: the lines printed under the buyer's name on the
signed paper (the confirmed version's), so a signed contract printed again names the buyer where he
lived when he signed, not where he lives today. Nullable, nothing backfilled: a contract signed
before this holds no address, and it keeps printing the current one (none is invented for it).

Downgrade drops the column.

Revision ID: e4a1c7d93b20
Revises: cf27666017a8
Create Date: 2026-12-27 05:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e4a1c7d93b20"
down_revision: str | Sequence[str] | None = "cf27666017a8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("sales_contract_version", sa.Column("buyer_address", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("sales_contract_version", "buyer_address")
