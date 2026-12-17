"""finance branch root (KAN-1183, FIN1-01 PR 1; ADR-015, ADR-288)

Branches the finance context's own migration chain forward from
b36486886126 — the frozen shared trunk. No schema change; this revision
exists only to establish the branch point. Finance's tables come with the
later tickets of Finance build slice 1, descend from here, in
alembic/versions/finance/, and never touch another context's tables.

Revision ID: 4b1f0c2e9a17
Revises: b36486886126
Create Date: 2026-12-16 15:00:00.000000

"""

from typing import Sequence, Union

# revision identifiers, used by Alembic.
revision: str = '4b1f0c2e9a17'
down_revision: Union[str, Sequence[str], None] = 'b36486886126'
branch_labels: Union[str, Sequence[str], None] = ('finance',)
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
