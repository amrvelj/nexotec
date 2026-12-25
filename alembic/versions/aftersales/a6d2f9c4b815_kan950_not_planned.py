"""KAN-950: the workshop status «Nicht eingeplant»

Anto, 2026-12-25 (answer C3): an order whose car is not here and never was reads «Geplant» only
while a live booking plans it — its drop-off or work on a group; the pick-up alone does not. Else it
is «Nicht eingeplant» (`not_planned`). A cancelled order whose car never came has no workshop status:
the projection's `status` may be empty.

- `ck_service_order_workshop_status_status_enum` takes `not_planned`; `status` may be null.
- The rows that read `planned` are worked out once with the new rule, written here as SQL (ADR-133:
  a migration never reads a moving application module, `workshop_status.work_out`). `planned` was
  written only for an order without a stay, so no stay is asked.

**While the previous version still runs.** It cannot read `not_planned`: a list page or an order that
holds one fails there (`LookupError`, a 500); an empty status it reads as «Geplant». Two deploys would
be needed only where both serve at once, and the web service never does: it carries a disk, so Render
stops the old instance before the new one starts and runs this migration (render.yaml, ADR-081 as
amended, KAN-402), and production copies that block. No outbox worker is provisioned. Where one runs
(docker compose, a later production), stop it before the upgrade, as for KAN-464: a previous worker
would retry a booking fact it cannot apply, and keep «Geplant» on an order whose last booking it
projected as released, until the order's next change. A browser tab left open on the previous
client cannot show the new value either: the list or the order goes blank until it is reloaded.

Downgrade: `not_planned` and the empty status read `planned` again, as before this revision.

Revision ID: a6d2f9c4b815
Revises: c5e1a7d3f902
Create Date: 2026-12-25 10:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import context, op
from app.core.enum_type import enum_check_condition, enum_check_name

# revision identifiers, used by Alembic.
revision: str = 'a6d2f9c4b815'
down_revision: str | Sequence[str] | None = 'c5e1a7d3f902'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = 'service_order_workshop_status'
_CHECK = enum_check_name(_TABLE, 'status')
_STATUSES = ['planned', 'car_here', 'in_work', 'work_done', 'checked', 'ready_for_pickup', 'handed_over']

_CANCELLED_NEVER_CAME = """
UPDATE service_order_workshop_status AS s
   SET status = NULL, refreshed_at = now()
  FROM service_order AS o
 WHERE o.id = s.service_order_id
   AND s.status = 'planned'
   AND o.state = 'cancelled'
"""
_NOT_PLANNED = """
UPDATE service_order_workshop_status AS s
   SET status = 'not_planned', refreshed_at = now()
 WHERE s.status = 'planned'
   AND NOT EXISTS (
         SELECT 1
           FROM service_order_booking AS b
          WHERE b.service_order_id = s.service_order_id
            AND b.status = 'booked'
            AND b.kind IN ('drop_off', 'work')
       )
"""


def upgrade() -> None:
    """Upgrade schema."""
    op.alter_column(_TABLE, 'status', existing_type=sa.String(length=24), nullable=True)
    op.drop_constraint(_CHECK, _TABLE, type_='check')
    op.create_check_constraint(_CHECK, _TABLE, enum_check_condition('status', ['not_planned', *_STATUSES]))
    if context.is_offline_mode():
        op.execute("-- KAN-950 rework of the planned rows skipped: it reads rows and needs a live database")
    else:
        op.execute(_CANCELLED_NEVER_CAME)
        op.execute(_NOT_PLANNED)


def downgrade() -> None:
    """Downgrade schema."""
    op.execute(f"UPDATE {_TABLE} SET status = 'planned' WHERE status = 'not_planned' OR status IS NULL")
    op.drop_constraint(_CHECK, _TABLE, type_='check')
    op.create_check_constraint(_CHECK, _TABLE, enum_check_condition('status', _STATUSES))
    op.alter_column(_TABLE, 'status', existing_type=sa.String(length=24), nullable=False)
