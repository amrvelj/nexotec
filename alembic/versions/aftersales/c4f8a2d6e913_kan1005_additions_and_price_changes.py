"""KAN-1005 PR-6: an asked addition is its own job; «Preisänderung»

Slice 2, section 3.7 (ruling 188, D3 = A; ruling 101, decision 167); checks 136, 142, 143;
ADR-276, ADR-332.

- `service_order_job.addition_of_job_id` / `addition_number`: a job opened by an asked
  addition to an accepted job («Ergänzung n»), numbered per order, never reused (a partial
  unique index). Both null for every existing job: no backfill.
- `service_order_price_change` and `service_order_price_change_answer`: a higher price on an
  accepted line, and what became of it. Append-only: the database refuses UPDATE and DELETE
  (`app.core.append_only`, Postgres only).

Downgrade: the refusals go, then the tables and the columns. An «Ergänzung» job reads as an
ordinary job after a downgrade, and a line's open price change is forgotten (the line keeps the
accepted price, which is what was billed).

Revision ID: c4f8a2d6e913
Revises: b7e3c9a1d452
Create Date: 2026-12-09 08:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

import app.core.types
from alembic import op
from app.core.append_only import allow_changes, refuse_changes

# revision identifiers, used by Alembic.
revision: str = 'c4f8a2d6e913'
down_revision: str | Sequence[str] | None = 'b7e3c9a1d452'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _audit_columns() -> list[sa.Column]:
    return [
        sa.Column('id', app.core.types.GUID(), nullable=False),
        sa.Column('tenant_id', app.core.types.GUID(), nullable=False),
        sa.Column('created_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
        sa.Column('updated_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
        sa.Column('created_by', app.core.types.GUID(), nullable=True),
        sa.Column('updated_by', app.core.types.GUID(), nullable=True),
    ]


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table('service_order_job') as batch:
        batch.add_column(sa.Column('addition_of_job_id', app.core.types.GUID(), nullable=True))
        batch.add_column(sa.Column('addition_number', sa.Integer(), nullable=True))
        batch.create_foreign_key(
            'fk_service_order_job_addition_of_job_id_service_order_job', 'service_order_job',
            ['addition_of_job_id'], ['id'],
        )
        batch.create_check_constraint(
            'ck_service_order_job_addition', '(addition_of_job_id IS NULL) = (addition_number IS NULL)'
        )
    op.create_index(op.f('ix_service_order_job_addition_of_job_id'), 'service_order_job', ['addition_of_job_id'], unique=False)
    op.create_index(
        'uq_service_order_job_addition_number', 'service_order_job', ['service_order_id', 'addition_number'],
        unique=True, postgresql_where=sa.text('addition_number IS NOT NULL'),
        sqlite_where=sa.text('addition_number IS NOT NULL'),
    )
    op.create_table('service_order_price_change',
    sa.Column('service_order_id', app.core.types.GUID(), nullable=False),
    sa.Column('job_id', app.core.types.GUID(), nullable=False),
    sa.Column('position_id', app.core.types.GUID(), nullable=False, comment='The service_order_position (same context); no FK: the position may go.'),
    sa.Column('position_text', sa.String(length=1000), nullable=False),
    sa.Column('old_unit_price', sa.Numeric(precision=12, scale=4), nullable=False),
    sa.Column('old_price_entered', sa.String(length=8), nullable=False),
    sa.Column('old_vat_rate', sa.Numeric(precision=5, scale=2), nullable=False),
    sa.Column('old_net', sa.Numeric(precision=12, scale=4), nullable=False),
    sa.Column('old_gross', sa.Numeric(precision=12, scale=4), nullable=False),
    sa.Column('new_unit_price', sa.Numeric(precision=12, scale=4), nullable=False),
    sa.Column('new_price_entered', sa.String(length=8), nullable=False),
    sa.Column('new_vat_rate', sa.Numeric(precision=5, scale=2), nullable=False),
    sa.Column('new_net', sa.Numeric(precision=12, scale=4), nullable=False),
    sa.Column('new_gross', sa.Numeric(precision=12, scale=4), nullable=False),
    sa.Column('new_rate_source', sa.String(length=16), nullable=False),
    sa.Column('new_labour_rate_id', app.core.types.GUID(), nullable=True, comment='Owned by the platform context (LabourRate.id or LabourRateAgreement.id). No DB-level FK.'),
    sa.Column('new_rate_valid_from', sa.Date(), nullable=True),
    sa.Column('diff_net', sa.Numeric(precision=12, scale=4), nullable=False),
    sa.Column('diff_gross', sa.Numeric(precision=12, scale=4), nullable=False),
    sa.Column('raised_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('raised_by', app.core.types.GUID(), nullable=True, comment='Owned by the platform context (User.id). No DB-level FK.'),
    *_audit_columns(),
    sa.CheckConstraint('diff_net > 0', name='ck_service_order_price_change_higher'),
    sa.CheckConstraint("old_price_entered IN ('net', 'gross')", name='ck_service_order_price_change_old_price_entered_enum'),
    sa.CheckConstraint("new_price_entered IN ('net', 'gross')", name='ck_service_order_price_change_new_price_entered_enum'),
    sa.CheckConstraint("new_rate_source IN ('agreement', 'category_rate', 'typed')", name='ck_service_order_price_change_new_rate_source_enum'),
    sa.ForeignKeyConstraint(['job_id'], ['service_order_job.id'], ),
    sa.ForeignKeyConstraint(['service_order_id'], ['service_order.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_service_order_price_change_position_id'), 'service_order_price_change', ['position_id'], unique=False)
    op.create_index(op.f('ix_service_order_price_change_service_order_id'), 'service_order_price_change', ['service_order_id'], unique=False)
    op.create_index(op.f('ix_service_order_price_change_tenant_id'), 'service_order_price_change', ['tenant_id'], unique=False)
    op.create_table('service_order_price_change_answer',
    sa.Column('service_order_id', app.core.types.GUID(), nullable=False),
    sa.Column('price_change_id', app.core.types.GUID(), nullable=False),
    sa.Column('result', sa.String(length=16), nullable=False),
    sa.Column('channel', sa.String(length=16), nullable=True),
    sa.Column('note', sa.String(length=1000), nullable=True),
    sa.Column('recorded_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('recorded_by', app.core.types.GUID(), nullable=True, comment='Owned by the platform context (User.id). No DB-level FK.'),
    *_audit_columns(),
    sa.CheckConstraint("(result = 'withdrawn') = (channel IS NULL)", name='ck_service_order_price_change_answer_channel'),
    sa.CheckConstraint("result <> 'declined' OR (note IS NOT NULL AND length(trim(note)) > 0)", name='ck_service_order_price_change_answer_note'),
    sa.CheckConstraint("result IN ('accepted', 'declined', 'withdrawn')", name='ck_service_order_price_change_answer_result_enum'),
    sa.CheckConstraint("channel IN ('desk', 'phone', 'message')", name='ck_service_order_price_change_answer_channel_enum'),
    sa.ForeignKeyConstraint(['price_change_id'], ['service_order_price_change.id'], ),
    sa.ForeignKeyConstraint(['service_order_id'], ['service_order.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('price_change_id')
    )
    op.create_index(op.f('ix_service_order_price_change_answer_service_order_id'), 'service_order_price_change_answer', ['service_order_id'], unique=False)
    op.create_index(op.f('ix_service_order_price_change_answer_tenant_id'), 'service_order_price_change_answer', ['tenant_id'], unique=False)
    bind = op.get_bind()
    refuse_changes(bind, 'service_order_price_change')
    refuse_changes(bind, 'service_order_price_change_answer')


def downgrade() -> None:
    """Downgrade schema."""
    bind = op.get_bind()
    allow_changes(bind, 'service_order_price_change_answer')
    allow_changes(bind, 'service_order_price_change')
    op.drop_index(op.f('ix_service_order_price_change_answer_tenant_id'), table_name='service_order_price_change_answer')
    op.drop_index(op.f('ix_service_order_price_change_answer_service_order_id'), table_name='service_order_price_change_answer')
    op.drop_table('service_order_price_change_answer')
    op.drop_index(op.f('ix_service_order_price_change_tenant_id'), table_name='service_order_price_change')
    op.drop_index(op.f('ix_service_order_price_change_service_order_id'), table_name='service_order_price_change')
    op.drop_index(op.f('ix_service_order_price_change_position_id'), table_name='service_order_price_change')
    op.drop_table('service_order_price_change')
    op.drop_index('uq_service_order_job_addition_number', table_name='service_order_job', postgresql_where=sa.text('addition_number IS NOT NULL'), sqlite_where=sa.text('addition_number IS NOT NULL'))
    op.drop_index(op.f('ix_service_order_job_addition_of_job_id'), table_name='service_order_job')
    with op.batch_alter_table('service_order_job') as batch:
        batch.drop_constraint('ck_service_order_job_addition', type_='check')
        batch.drop_constraint('fk_service_order_job_addition_of_job_id_service_order_job', type_='foreignkey')
        batch.drop_column('addition_number')
        batch.drop_column('addition_of_job_id')
