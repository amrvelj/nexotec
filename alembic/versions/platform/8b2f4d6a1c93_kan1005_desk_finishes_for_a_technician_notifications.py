"""the desk finishes for a technician: two notifications (KAN-1005)

Two `notification_event` rows (ruling 211 of 5.12.2026: «the technician is told»):

- `assignment.workshop_position_done_for` — the desk marked a labour position done for him;
- `assignment.workshop_clock_added` — the desk added worked time for him.

Raised by platform's consumers of Aftersales' `aftersales.service_order_position.done`
(when it carries `recordedBy`) and `aftersales.service_order_clock.added` (ADR-172; Aftersales
never calls `notify`). Immediate by default and switchable, like the family's other events.
The rows are literals here (ADR-133); `tests/platform/test_migrated_notification_catalogue.py`
keeps them equal to `app/platform/identity/services/notification_catalogue.py`.

Revision ID: 8b2f4d6a1c93
Revises: 99538524fba1
Create Date: 2026-12-08 13:40:00.000000

"""

import uuid
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op
from app.core.types import GUID

# revision identifiers, used by Alembic.
revision: str = "8b2f4d6a1c93"
down_revision: str | Sequence[str] | None = "99538524fba1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ROWS = (
    (uuid.UUID("019afd2e-6a41-7c3b-9d15-2b7e0c4f8a61"), "assignment.workshop_position_done_for", "workshopPositionDoneFor"),
    (uuid.UUID("019afd2e-6a41-7c3b-9d15-2b7e0c4f8a62"), "assignment.workshop_clock_added", "workshopClockAdded"),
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
