"""kan1876 where and when a presence ended is written once (KAN-1876; ADR-276, ADR-522)

`worktime_presence.end_source` and `end_recorded_at` are filled in once and then
stay: the trigger of `c47d1e92ab05` lets them be changed and emptied again, so a second
one of worktime's own stands beside it. With them a presence once ended is never open
again. No row changes.

Revision ID: 5e8b20d7c4f3
Revises: c47d1e92ab05
Create Date: 2026-12-30 21:00:00.000000

"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '5e8b20d7c4f3'
down_revision: Union[str, Sequence[str], None] = 'c47d1e92ab05'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_END_WRITTEN_ONCE = (
    (
        "CREATE OR REPLACE FUNCTION worktime_presence_end_written_once() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
        "IF OLD.end_source IS NOT NULL AND NEW.end_source IS DISTINCT FROM OLD.end_source "
        "OR OLD.end_recorded_at IS NOT NULL AND NEW.end_recorded_at IS DISTINCT FROM OLD.end_recorded_at THEN "
        "RAISE EXCEPTION 'UPDATE on worktime_presence is refused: where and when its end was recorded is written "
        "once (ADR-276)' USING ERRCODE = '23001'; END IF; RETURN NEW; END $$"
    ),
    (
        "CREATE OR REPLACE TRIGGER trg_worktime_presence_end_written_once BEFORE UPDATE ON worktime_presence "
        "FOR EACH ROW EXECUTE FUNCTION worktime_presence_end_written_once()"
    ),
)


def upgrade() -> None:
    """Upgrade schema."""
    if op.get_bind().dialect.name != 'postgresql':
        return
    for statement in _END_WRITTEN_ONCE:
        op.execute(statement)


def downgrade() -> None:
    """Downgrade schema."""
    if op.get_bind().dialect.name != 'postgresql':
        return
    op.execute("DROP TRIGGER IF EXISTS trg_worktime_presence_end_written_once ON worktime_presence")
    op.execute("DROP FUNCTION IF EXISTS worktime_presence_end_written_once()")
