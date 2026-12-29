"""the notifications of an absence (KAN-1873)

Five `notification_event` rows of the family `assignment`, raised by platform's consumers of
worktime's `worktime.absence.*` facts (ADR-172):

- `assignment.absence_requested`, `assignment.absence_reported`: to who decides for the person;
- `assignment.absence_approved`, `assignment.absence_refused`, `assignment.absence_changed`: to the person.

Immediate by default and switchable, like the family's other events. The rows are literals here
(ADR-133); `tests/platform/test_migrated_notification_catalogue.py` keeps them equal to
`app/platform/identity/services/notification_catalogue.py`.

Revision ID: b60d2f8e417a
Revises: 286477e50527
Create Date: 2026-12-29 18:00:00.000000

"""

import uuid
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op
from app.core.types import GUID

# revision identifiers, used by Alembic.
revision: str = "b60d2f8e417a"
down_revision: str | Sequence[str] | None = "286477e50527"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ROWS = (
    (uuid.UUID("019b6a51-7d20-7e14-8c36-5a9f1b3d7c01"), "assignment.absence_requested", "absenceRequested"),
    (uuid.UUID("019b6a51-7d20-7e14-8c36-5a9f1b3d7c02"), "assignment.absence_reported", "absenceReported"),
    (uuid.UUID("019b6a51-7d20-7e14-8c36-5a9f1b3d7c03"), "assignment.absence_approved", "absenceApproved"),
    (uuid.UUID("019b6a51-7d20-7e14-8c36-5a9f1b3d7c04"), "assignment.absence_refused", "absenceRefused"),
    (uuid.UUID("019b6a51-7d20-7e14-8c36-5a9f1b3d7c05"), "assignment.absence_changed", "absenceChanged"),
)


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
                "id": event_id,
                "code": code,
                "family": "assignment",
                "default_timing": "immediate",
                "switchable": True,
                "title_key": f"notifications.events.{key}.title",
                "body_key": f"notifications.events.{key}.body",
            }
            for event_id, code, key in _ROWS
        ],
    )


def downgrade() -> None:
    # The inbox rows name the code (a foreign key): they go first.
    for _, code, _ in _ROWS:
        op.execute(sa.text("DELETE FROM notification WHERE event_code = :code").bindparams(code=code))
        op.execute(sa.text("DELETE FROM notification_event WHERE code = :code").bindparams(code=code))
