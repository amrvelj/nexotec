"""somebody else corrected one's clock (KAN-814 part 3b)

One `notification_event` row, `assignment.workshop_clock_corrected` (decision 81:
«the person is told»): when the desk corrects a technician's clock, he is told.
Raised by platform's consumer of Aftersales' `aftersales.service_order_clock.corrected`
fact (ADR-172; Aftersales never calls `notify`). Immediate by default and switchable,
like the family's other events. The row is a literal here (ADR-133);
`tests/platform/test_migrated_notification_catalogue.py` keeps it equal to
`app/platform/identity/services/notification_catalogue.py`.

Revision ID: 6d0c3b1e9a27
Revises: 3874b897cba0
Create Date: 2026-11-30 11:00:00.000000

"""

import uuid
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op
from app.core.types import GUID

# revision identifiers, used by Alembic.
revision: str = "6d0c3b1e9a27"
down_revision: str | Sequence[str] | None = "3874b897cba0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CODE = "assignment.workshop_clock_corrected"
_EVENT_ID = uuid.UUID("01a22c19-501f-70ec-92b1-4f2f0f27e7c5")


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
                "title_key": "notifications.events.workshopClockCorrected.title",
                "body_key": "notifications.events.workshopClockCorrected.body",
            }
        ],
    )


def downgrade() -> None:
    # The inbox rows name the code (a foreign key): they go first.
    op.execute(sa.text("DELETE FROM notification WHERE event_code = :code").bindparams(code=_CODE))
    op.execute(sa.text("DELETE FROM notification_event WHERE code = :code").bindparams(code=_CODE))
