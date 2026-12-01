"""KAN-891: «Kontrolle nicht bestanden» moves into the workshop-status projection

Anto, 2026-12-01, Q3 option A: the mark means a fail is still open — the
latest check failed **and a check is still needed**. It was worked out on read
from the latest check alone; it is now worked out by
`workshop_status.refresh` (the projection's one writer), like the status
beside it, so the list keeps sorting and filtering it in SQL.

The new column is backfilled once with the same rule, written out here as SQL
(ADR-133: a migration never reads a moving application module): the latest
check failed, and a labour position with «Prüfung nötig» counts — on an
accepted job not stopped, or done on a job not stopped that waits for the
answer again after an acceptance (`workshop_status.labour_to_check`). From then
on every write that changes an input refreshes it.

Revision ID: 170c05a055ee
Revises: d401318adf54
Create Date: 2026-12-01 09:54:07.209322

"""
from typing import Sequence, Union

from alembic import context, op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '170c05a055ee'
down_revision: Union[str, Sequence[str], None] = 'd401318adf54'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_BACKFILL = """
UPDATE service_order_workshop_status AS s
   SET quality_check_failed = true
 WHERE (
         SELECT NOT c.passed
           FROM service_order_quality_check AS c
          WHERE c.service_order_id = s.service_order_id
          ORDER BY c.checked_at DESC, c.id DESC
          LIMIT 1
       ) IS TRUE
   AND EXISTS (
         SELECT 1
           FROM service_order_position AS p
           JOIN service_order_job AS j ON j.id = p.job_id
          WHERE p.service_order_id = s.service_order_id
            AND p.kind IN ('labour_fixed', 'labour_time')
            AND p.check_needed
            AND j.stopped_at IS NULL
            AND (
                  j.answer_state = 'accepted'
               OR (
                    j.answer_state = 'waiting'
                AND p.state = 'done'
                AND EXISTS (
                      SELECT 1
                        FROM service_order_job_answer AS a
                       WHERE a.job_id = j.id
                         AND a.result = 'accepted'
                    )
                  )
                )
       )
"""


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('service_order_workshop_status', sa.Column('quality_check_failed', sa.Boolean(), server_default=sa.text('false'), nullable=False))
    if context.is_offline_mode():
        op.execute("-- KAN-891 backfill of quality_check_failed skipped: it reads rows and needs a live database")
    else:
        op.execute(_BACKFILL)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('service_order_workshop_status', 'quality_check_failed')
