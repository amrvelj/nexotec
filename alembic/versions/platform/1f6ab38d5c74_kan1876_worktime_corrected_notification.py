"""the notification of a corrected working time (KAN-1876)

One `notification_event` row of the family `assignment`, `assignment.worktime_corrected`: somebody else wrote the
person's working time of a day by hand. Raised by platform's consumer of worktime's `worktime.day.corrected`
(ADR-172).

Immediate by default and switchable, like the family's other events. The row is a literal here (ADR-133);
`tests/platform/test_migrated_notification_catalogue.py` keeps it equal to
`app/platform/identity/services/notification_catalogue.py`.

Revision ID: 1f6ab38d5c74
Revises: f18a7c3b9e52
Create Date: 2026-12-30 19:30:00.000000

"""

import uuid
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op
from app.core.types import GUID

# revision identifiers, used by Alembic.
revision: str = "1f6ab38d5c74"
down_revision: str | Sequence[str] | None = "f18a7c3b9e52"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CODE = "assignment.worktime_corrected"


def upgrade() -> None:
    op.bulk_insert(
        sa.table(
            "notification_event",
            sa.column("id", GUID()),
            sa.column("code", sa.String()),
            sa.column("family", sa.String()),
            sa.column("default_timing", sa.String()),
            sa.column("switchable", sa.Boolean()),
            sa.column("title_key", sa.String()),
            sa.column("body_key", sa.String()),
        ),
        [
            {
                "id": uuid.UUID("019b7093-5e40-7a26-9c18-3f6d0b8e4a71"),
                "code": _CODE,
                "family": "assignment",
                "default_timing": "immediate",
                "switchable": True,
                "title_key": "notifications.events.worktimeCorrected.title",
                "body_key": "notifications.events.worktimeCorrected.body",
            }
        ],
    )


def downgrade() -> None:
    # The inbox rows name the code (a foreign key): they go first.
    op.execute(sa.text("DELETE FROM notification WHERE event_code = :code").bindparams(code=_CODE))
    op.execute(sa.text("DELETE FROM notification_event WHERE code = :code").bindparams(code=_CODE))
