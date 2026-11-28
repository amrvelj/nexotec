"""the workshop's first staff notification: a job stopped (KAN-861)

One `notification_event` row, `assignment.workshop_job_stopped` (ruling 48):
when the customer stops a workshop job while clocks run on it, each person
whose clock stopped is told to stop working on it. Raised by platform's
consumer of Aftersales' `aftersales.service_order_job.stopped` fact (ADR-172;
Aftersales never calls `notify`). The `assignment` family's first event;
immediate by default and switchable. The row is a literal here (ADR-133);
`tests/platform/test_migrated_notification_catalogue.py` keeps it equal to
`app/platform/identity/services/notification_catalogue.py`.

Revision ID: fa8b91bcb4e3
Revises: b2899e03c44e
Create Date: 2026-11-28 10:40:00.000000

"""

import uuid
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from app.core.types import GUID

# revision identifiers, used by Alembic.
revision: str = "fa8b91bcb4e3"
down_revision: Union[str, Sequence[str], None] = "b2899e03c44e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_CODE = "assignment.workshop_job_stopped"
_EVENT_ID = uuid.UUID("01a2227e-623c-7377-8dc3-aa942bbf5557")


def _table() -> sa.Table:
    return sa.table(
        "notification_event",
        sa.column("id", GUID()),
        sa.column("code", sa.String()),
        sa.column("family", sa.String()),
        sa.column("default_timing", sa.String()),
        sa.column("switchable", sa.Boolean()),
        sa.column("title_key", sa.String()),
        sa.column("body_key", sa.String()),
    )


def upgrade() -> None:
    op.bulk_insert(
        _table(),
        [
            {
                "id": _EVENT_ID,
                "code": _CODE,
                "family": "assignment",
                "default_timing": "immediate",
                "switchable": True,
                "title_key": "notifications.events.workshopJobStopped.title",
                "body_key": "notifications.events.workshopJobStopped.body",
            }
        ],
    )


def downgrade() -> None:
    # The inbox rows name the code (a foreign key): they go first.
    op.execute(sa.text("DELETE FROM notification WHERE event_code = :code").bindparams(code=_CODE))
    op.execute(sa.text("DELETE FROM notification_event WHERE code = :code").bindparams(code=_CODE))
