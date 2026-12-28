"""worktime branch root (KAN-1872, ADR-015, ADR-522)

Branches the worktime context's own migration chain forward from
b36486886126 — the frozen shared trunk. No schema change; this revision
exists only to establish the branch point. worktime's tables descend from
here, in alembic/versions/worktime/, and never touch another context's
tables.

Revision ID: c1f0a7d4e820
Revises: b36486886126
Create Date: 2026-12-28 21:00:00.000000

"""

from typing import Sequence, Union

# revision identifiers, used by Alembic.
revision: str = 'c1f0a7d4e820'
down_revision: Union[str, Sequence[str], None] = 'b36486886126'
branch_labels: Union[str, Sequence[str], None] = ('worktime',)
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
