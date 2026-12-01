"""a quality check failed (KAN-815)

One `notification_event` row, `assignment.workshop_quality_check_failed` (decision 58:
«the people who worked on it see the note»): when a quality check fails, everyone who
clocked on the order is told, with the note. Raised by platform's consumer of
Aftersales' `aftersales.service_order_quality_check.failed` fact (ADR-172; Aftersales never calls `notify`). Immediate by default and switchable,
like the family's other events. The row is a literal here (ADR-133);
`tests/platform/test_migrated_notification_catalogue.py` keeps it equal to
`app/platform/identity/services/notification_catalogue.py`.

Revision ID: 7a3e5c9b1d42
Revises: 6d0c3b1e9a27
Create Date: 2026-11-30 15:00:00.000000

"""

import uuid
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op
from app.core.types import GUID

# revision identifiers, used by Alembic.
revision: str = "7a3e5c9b1d42"
down_revision: str | Sequence[str] | None = "6d0c3b1e9a27"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CODE = "assignment.workshop_quality_check_failed"
_EVENT_ID = uuid.UUID("01a22cca-6cf3-71da-9ab0-bc7da60329b9")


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
                "title_key": "notifications.events.workshopQualityCheckFailed.title",
                "body_key": "notifications.events.workshopQualityCheckFailed.body",
            }
        ],
    )


def downgrade() -> None:
    # The inbox rows name the code (a foreign key): they go first.
    op.execute(sa.text("DELETE FROM notification WHERE event_code = :code").bindparams(code=_CODE))
    op.execute(sa.text("DELETE FROM notification_event WHERE code = :code").bindparams(code=_CODE))
