"""KAN-891: «Kontrolle nicht bestanden» moves into the workshop-status projection

Anto, 2026-12-01, Q3 option A: the mark means a fail is still open — the
latest check failed and a job it judged (`judged_job_ids`), neither declined
nor stopped, still has labour with «Prüfung nötig». It was worked out on read
from the latest check alone; it is now worked out by `workshop_status.refresh`
(the projection's one writer), like the status beside it, so the list keeps
sorting and filtering it in SQL.

The new column is backfilled once with the same rule, written out here as SQL
(ADR-133: a migration never reads a moving application module,
`workshop_status.fail_positions`). From then on every write that changes an
input refreshes it.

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
  FROM (
        SELECT DISTINCT ON (c.service_order_id) c.service_order_id, c.passed, c.judged_job_ids
          FROM service_order_quality_check AS c
         ORDER BY c.service_order_id, c.checked_at DESC, c.id DESC
       ) AS latest
 WHERE latest.service_order_id = s.service_order_id
   AND NOT latest.passed
   AND EXISTS (
         SELECT 1
           FROM service_order_position AS p
           JOIN service_order_job AS j ON j.id = p.job_id
          WHERE p.service_order_id = s.service_order_id
            AND p.kind IN ('labour_fixed', 'labour_time')
            AND p.check_needed
            AND j.answer_state <> 'declined'
            AND j.stopped_at IS NULL
            AND j.id::text IN (SELECT json_array_elements_text(latest.judged_job_ids))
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
