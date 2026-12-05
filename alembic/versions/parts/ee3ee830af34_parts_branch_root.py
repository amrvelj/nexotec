"""parts branch root (KAN-963, ADR-015)

Branches the parts context's own migration chain forward from b36486886126 —
the frozen shared trunk. No schema change; this revision exists only to
establish the branch point. Parts' tables (KAN-963 onward: Aftersales build
slice 2) descend from here, in alembic/versions/parts/, and never touch
another context's tables.

Revision ID: ee3ee830af34
Revises: b36486886126
Create Date: 2026-12-04 12:30:00.000000

"""

from typing import Sequence, Union

# revision identifiers, used by Alembic.
revision: str = 'ee3ee830af34'
down_revision: Union[str, Sequence[str], None] = 'b36486886126'
branch_labels: Union[str, Sequence[str], None] = ('parts',)
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
