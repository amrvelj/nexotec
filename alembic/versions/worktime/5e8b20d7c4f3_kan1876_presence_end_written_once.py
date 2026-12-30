"""kan1876 where and when a presence ended is written once (KAN-1876; ADR-276, ADR-522)

`worktime_presence.end_source` and `end_recorded_at` are filled in once and then
stay: the trigger of `c47d1e92ab05` let them be changed and emptied again. With them
a presence once ended is never open again. No row changes.

Revision ID: 5e8b20d7c4f3
Revises: c47d1e92ab05
Create Date: 2026-12-30 21:00:00.000000

"""
from typing import Sequence, Union

from alembic import op

from app.core.append_only import refuse_changes

# revision identifiers, used by Alembic.
revision: str = '5e8b20d7c4f3'
down_revision: Union[str, Sequence[str], None] = 'c47d1e92ab05'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_UPDATABLE = ('started_at', 'ended_at', 'version', 'updated_at', 'updated_by')
_WRITTEN_ONCE = ('end_source', 'end_recorded_at')


def upgrade() -> None:
    """Upgrade schema."""
    refuse_changes(
        op.get_bind(), 'worktime_presence', updatable_columns=_UPDATABLE, write_once_columns=_WRITTEN_ONCE
    )


def downgrade() -> None:
    """Downgrade schema: the trigger as `c47d1e92ab05` installed it."""
    refuse_changes(op.get_bind(), 'worktime_presence', updatable_columns=(*_UPDATABLE, *_WRITTEN_ONCE))
