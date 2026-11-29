"""a colleague marked a position done while one's clock ran (KAN-814 part 2a)

One `notification_event` row, `assignment.workshop_position_done` (decision 56,
criterion 5): when a technician marks a labour position done while a
colleague's clock runs on it, the colleague's clock ends and he is told.
Raised by platform's consumer of Aftersales' `aftersales.service_order_position.done`
fact (ADR-172; Aftersales never calls `notify`). Immediate by default and
switchable, like the family's first event. The row is a literal here (ADR-133);
`tests/platform/test_migrated_notification_catalogue.py` keeps it equal to
`app/platform/identity/services/notification_catalogue.py`.

Revision ID: 3874b897cba0
Revises: fa8b91bcb4e3
Create Date: 2026-11-29 15:30:00.000000

"""

import uuid
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from app.core.types import GUID

# revision identifiers, used by Alembic.
revision: str = "3874b897cba0"
down_revision: Union[str, Sequence[str], None] = "fa8b91bcb4e3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_CODE = "assignment.workshop_position_done"
_EVENT_ID = uuid.UUID("01a227dc-fa2f-742a-a354-8e12ae7e57df")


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
                "title_key": "notifications.events.workshopPositionDone.title",
                "body_key": "notifications.events.workshopPositionDone.body",
            }
        ],
    )


def downgrade() -> None:
    # The inbox rows name the code (a foreign key): they go first.
    op.execute(sa.text("DELETE FROM notification WHERE event_code = :code").bindparams(code=_CODE))
    op.execute(sa.text("DELETE FROM notification_event WHERE code = :code").bindparams(code=_CODE))
