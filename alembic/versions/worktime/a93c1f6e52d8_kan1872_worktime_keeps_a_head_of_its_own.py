"""kan1872 worktime keeps a head of its own (KAN-1872)

Changes nothing in the database. Planning's 7e3d5f08a1b9 depends on
d4a6190be27c; were that worktime's head, `alembic_version` would never hold it
and the check «the database stands at every head» would fail. With this
revision after it, worktime's row is there.

Revision ID: a93c1f6e52d8
Revises: d4a6190be27c
Create Date: 2026-12-28 23:20:00.000000

"""
from typing import Sequence, Union


# revision identifiers, used by Alembic.
revision: str = 'a93c1f6e52d8'
down_revision: Union[str, Sequence[str], None] = 'd4a6190be27c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""


def downgrade() -> None:
    """Downgrade schema."""
