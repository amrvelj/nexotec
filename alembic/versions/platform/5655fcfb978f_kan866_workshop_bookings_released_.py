"""the workshop order's advisor is told: bookings released (KAN-866)

One `notification_event` row, `assignment.workshop_bookings_released`
(decision 18, check 20): a decline, a delete or a stop of a workshop job
released planner bookings of an order, and the order's responsible advisor is
told — never about their own change. Raised by platform's consumer of
Aftersales' `aftersales.service_order_booking_release.decided` fact
(ADR-172; Aftersales never calls `notify`). Immediate by default and
switchable, as the `assignment` family is. The row is a literal here
(ADR-133); `tests/platform/test_migrated_notification_catalogue.py` keeps it
equal to `app/platform/identity/services/notification_catalogue.py`.

Revision ID: 5655fcfb978f
Revises: fa8b91bcb4e3
Create Date: 2026-11-29 08:00:00.000000

"""

import uuid
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from app.core.types import GUID

# revision identifiers, used by Alembic.
revision: str = "5655fcfb978f"
down_revision: Union[str, Sequence[str], None] = "fa8b91bcb4e3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_CODE = "assignment.workshop_bookings_released"
_EVENT_ID = uuid.UUID("01a2263e-fc84-7b31-b9c1-21e690a9108a")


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
                "title_key": "notifications.events.workshopBookingsReleased.title",
                "body_key": "notifications.events.workshopBookingsReleased.body",
            }
        ],
    )


def downgrade() -> None:
    # The inbox rows name the code (a foreign key): they go first.
    op.execute(sa.text("DELETE FROM notification WHERE event_code = :code").bindparams(code=_CODE))
    op.execute(sa.text("DELETE FROM notification_event WHERE code = :code").bindparams(code=_CODE))
