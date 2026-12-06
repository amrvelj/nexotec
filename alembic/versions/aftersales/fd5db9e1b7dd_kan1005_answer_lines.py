"""KAN-1005: the answer keeps its lines; a job with an answer is removed, never deleted

ADR-278 (1), (2) and (7); ADR-276; slice 2, section 3.7, check 213.

- `service_order_job_answer_line`: each line of the job copied beside the answer when it is
  recorded. Answers recorded before this revision keep their two amounts only: their lines
  were never kept, and nothing is invented for them (no backfill).
- `service_order_job.removed_at` / `removed_by`: «delete» on a job that has an answer marks
  it removed. Nullable; every existing job is live.
- The database refuses UPDATE and DELETE on `service_order_job_answer` and its lines
  (`app.core.append_only`, Postgres only).

Downgrade: the refusals go, then the table and the columns. A job marked removed reads as
live again after a downgrade — said here, since a downgrade cannot delete what the upgrade
kept.

Revision ID: fd5db9e1b7dd
Revises: ecc782a5d064
Create Date: 2026-12-06 14:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

import app.core.types
from app.core.append_only import allow_changes, refuse_changes


# revision identifiers, used by Alembic.
revision: str = 'fd5db9e1b7dd'
down_revision: Union[str, Sequence[str], None] = 'ecc782a5d064'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('service_order_job', sa.Column('removed_at', app.core.types.UTCDateTime(timezone=True), nullable=True))
    op.add_column('service_order_job', sa.Column('removed_by', app.core.types.GUID(), nullable=True, comment='Owned by the platform context (User.id). No DB-level FK.'))
    op.create_table('service_order_job_answer_line',
    sa.Column('answer_id', app.core.types.GUID(), nullable=False),
    sa.Column('service_order_id', app.core.types.GUID(), nullable=False),
    sa.Column('job_id', app.core.types.GUID(), nullable=False),
    sa.Column('position_id', app.core.types.GUID(), nullable=False, comment='The service_order_position copied (same context); no FK: the position may go.'),
    sa.Column('sort_index', sa.Integer(), nullable=False),
    sa.Column('kind', sa.String(length=16), nullable=False),
    sa.Column('text', sa.String(length=1000), nullable=False),
    sa.Column('quantity', sa.Numeric(precision=9, scale=2), nullable=True),
    sa.Column('time_unit', sa.String(length=16), nullable=True),
    sa.Column('work_units_per_hour', sa.Numeric(precision=7, scale=2), nullable=True),
    sa.Column('unit_price', sa.Numeric(precision=12, scale=4), nullable=True),
    sa.Column('price_entered', sa.String(length=8), nullable=True),
    sa.Column('vat_rate', sa.Numeric(precision=5, scale=2), nullable=True),
    sa.Column('unit_price_net', sa.Numeric(precision=12, scale=4), nullable=True),
    sa.Column('unit_price_gross', sa.Numeric(precision=12, scale=4), nullable=True),
    sa.Column('line_net', sa.Numeric(precision=12, scale=2), nullable=True),
    sa.Column('line_gross', sa.Numeric(precision=12, scale=2), nullable=True),
    sa.Column('id', app.core.types.GUID(), nullable=False),
    sa.Column('tenant_id', app.core.types.GUID(), nullable=False),
    sa.Column('created_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('updated_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('created_by', app.core.types.GUID(), nullable=True),
    sa.Column('updated_by', app.core.types.GUID(), nullable=True),
    sa.CheckConstraint("kind IN ('labour_fixed', 'labour_time', 'text')", name='ck_service_order_job_answer_line_kind_enum'),
    sa.CheckConstraint("price_entered IN ('net', 'gross')", name='ck_service_order_job_answer_line_price_entered_enum'),
    sa.CheckConstraint("time_unit IN ('hours', 'work_units')", name='ck_service_order_job_answer_line_time_unit_enum'),
    sa.ForeignKeyConstraint(['answer_id'], ['service_order_job_answer.id'], ),
    sa.ForeignKeyConstraint(['job_id'], ['service_order_job.id'], ),
    sa.ForeignKeyConstraint(['service_order_id'], ['service_order.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_service_order_job_answer_line_answer_id'), 'service_order_job_answer_line', ['answer_id'], unique=False)
    op.create_index(op.f('ix_service_order_job_answer_line_service_order_id'), 'service_order_job_answer_line', ['service_order_id'], unique=False)
    op.create_index(op.f('ix_service_order_job_answer_line_tenant_id'), 'service_order_job_answer_line', ['tenant_id'], unique=False)
    bind = op.get_bind()
    refuse_changes(bind, 'service_order_job_answer')
    refuse_changes(bind, 'service_order_job_answer_line')


def downgrade() -> None:
    """Downgrade schema."""
    bind = op.get_bind()
    allow_changes(bind, 'service_order_job_answer_line')
    allow_changes(bind, 'service_order_job_answer')
    op.drop_index(op.f('ix_service_order_job_answer_line_tenant_id'), table_name='service_order_job_answer_line')
    op.drop_index(op.f('ix_service_order_job_answer_line_service_order_id'), table_name='service_order_job_answer_line')
    op.drop_index(op.f('ix_service_order_job_answer_line_answer_id'), table_name='service_order_job_answer_line')
    op.drop_table('service_order_job_answer_line')
    op.drop_column('service_order_job', 'removed_by')
    op.drop_column('service_order_job', 'removed_at')
