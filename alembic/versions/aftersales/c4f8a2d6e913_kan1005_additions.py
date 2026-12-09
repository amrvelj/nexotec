"""KAN-1005 PR-6: an asked addition is its own job; a changed line is asked as a whole

Slice 2, section 3.7 (ruling 188, D3 = A; ruling 101, decision 167); checks 136, 142, 143;
ADR-276, ADR-332.

- `service_order_job.addition_of_job_id` / `addition_number`: a job opened by an asked
  addition to an accepted job («Ergänzung n»), numbered per order, never reused (a partial
  unique index). Both null for every existing job: no backfill.
- `service_order_position.replaces_position_id`: a copy on the «Ergänzung» asking a change of an
  accepted line as a whole (Anto, D4 follow-up A); `service_order_job_answer_line.replaces_position_id`
  keeps that name with the answer, so what the customer agreed to for the line is read back. Null
  everywhere before: no backfill. Adding a nullable column leaves the append-only trigger as it is.

Downgrade: the columns go. An «Ergänzung» job reads as an ordinary job after a downgrade, and an
open copy as a line of its own on it.

Revision ID: c4f8a2d6e913
Revises: a4d8e2c61f37
Create Date: 2026-12-09 08:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

import app.core.types
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'c4f8a2d6e913'
down_revision: str | Sequence[str] | None = 'a4d8e2c61f37'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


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
    # D4 follow-up A: a changed line asked as a whole — its copy on the «Ergänzung» names the
    # line it would replace, and the answer's kept line keeps that name.
    op.add_column('service_order_position', sa.Column('replaces_position_id', app.core.types.GUID(), nullable=True, comment='The service_order_position this copy would replace (same context); no FK: the line may go.'))
    op.create_index(op.f('ix_service_order_position_replaces_position_id'), 'service_order_position', ['replaces_position_id'], unique=False)
    op.add_column('service_order_job_answer_line', sa.Column('replaces_position_id', app.core.types.GUID(), nullable=True, comment='The service_order_position it replaced (same context); no FK: the position may go.'))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('service_order_job_answer_line', 'replaces_position_id')
    op.drop_index(op.f('ix_service_order_position_replaces_position_id'), table_name='service_order_position')
    op.drop_column('service_order_position', 'replaces_position_id')
    op.drop_index('uq_service_order_job_addition_number', table_name='service_order_job', postgresql_where=sa.text('addition_number IS NOT NULL'), sqlite_where=sa.text('addition_number IS NOT NULL'))
    op.drop_index(op.f('ix_service_order_job_addition_of_job_id'), table_name='service_order_job')
    with op.batch_alter_table('service_order_job') as batch:
        batch.drop_constraint('ck_service_order_job_addition', type_='check')
        batch.drop_constraint('fk_service_order_job_addition_of_job_id_service_order_job', type_='foreignkey')
        batch.drop_column('addition_number')
        batch.drop_column('addition_of_job_id')
