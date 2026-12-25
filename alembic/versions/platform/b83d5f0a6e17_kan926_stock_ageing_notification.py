"""the administration family's stock event: a car has reached an ageing threshold (KAN-926)

One `notification_event` row, `administration.stock_ageing` (FR-I-14, D-A-40;
Anto, 2026-12-11): a car in stock reached one of its Betrieb's ageing
thresholds (30/60/90 days unless it set its own), and the Betrieb's managers
are told in the app. Raised by platform's consumer of Stock's
`inventory.stock_item.ageing_threshold_crossed` fact (ADR-172). Immediate by
default and switchable. The row is a literal here (ADR-133);
`tests/platform/test_migrated_notification_catalogue.py` keeps it equal to
`app/platform/identity/services/notification_catalogue.py`.

Revision ID: b83d5f0a6e17
Revises: 9fb623c63efd
Create Date: 2026-12-25 18:05:00.000000

"""

import uuid
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op
from app.core.types import GUID

# revision identifiers, used by Alembic.
revision: str = "b83d5f0a6e17"
down_revision: str | Sequence[str] | None = "9fb623c63efd"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CODE = "administration.stock_ageing"
_EVENT_ID = uuid.UUID("019b561e-7c40-7d52-8b1f-5e0a6c93d214")


def _table() -> sa.TableClause:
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
                "family": "administration",
                "default_timing": "immediate",
                "switchable": True,
                "title_key": "notifications.events.stockAgeing.title",
                "body_key": "notifications.events.stockAgeing.body",
            }
        ],
    )


def downgrade() -> None:
    # The inbox rows name the code (a foreign key): they go first.
    op.execute(sa.text("DELETE FROM notification WHERE event_code = :code").bindparams(code=_CODE))
    op.execute(sa.text("DELETE FROM notification_event WHERE code = :code").bindparams(code=_CODE))
