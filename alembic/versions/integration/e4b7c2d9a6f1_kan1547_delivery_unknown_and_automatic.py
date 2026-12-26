"""KAN-1547 (AS11-19; ADR-422, ADR-458): a delivery whose outcome is unknown,
and a delivery with no user as author («automatisch»).

- `integration_message_delivery.status` gains `unknown`: the provider did not
  answer after the request left, so the message may or may not have gone.
  Nothing sends it again by itself; a later delivery report may settle it.
- `integration_message_delivery.author_user_id` becomes nullable: NULL is
  «automatisch», a message no user sent.

The downgrade refuses while a delivery holds `unknown` or has no author: it
does not turn a delivery into something it was not.

Revision ID: e4b7c2d9a6f1
Revises: ab2382228f1e
Create Date: 2026-12-26 15:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import context, op
from app.core.enum_type import enum_check_condition, enum_check_name
from app.core.types import GUID

# revision identifiers, used by Alembic.
revision: str = "e4b7c2d9a6f1"
down_revision: str | Sequence[str] | None = "ab2382228f1e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_DELIVERY = "integration_message_delivery"
_STATUS_CHECK = enum_check_name(_DELIVERY, "status")
_STATUSES_BEFORE = ["sent", "failed", "delivered", "undelivered", "read"]
_STATUSES_AFTER = [*_STATUSES_BEFORE, "unknown"]
_AUTHOR_COMMENT = "Owned by the platform context (User.id). No DB-level FK."


def upgrade() -> None:
    op.drop_constraint(_STATUS_CHECK, _DELIVERY, type_="check")
    op.create_check_constraint(_STATUS_CHECK, _DELIVERY, enum_check_condition("status", _STATUSES_AFTER))
    op.alter_column(
        _DELIVERY,
        "author_user_id",
        existing_type=GUID(),
        nullable=True,
        existing_comment=_AUTHOR_COMMENT,
        comment="Owned by the platform context (User.id); NULL is «automatisch». No DB-level FK.",
    )


def downgrade() -> None:
    if not context.is_offline_mode():
        held = op.get_bind().scalar(
            sa.text(f"SELECT COUNT(*) FROM {_DELIVERY} WHERE status = 'unknown' OR author_user_id IS NULL")
        )
        if held:
            raise RuntimeError(
                f"{held} deliveries are of unknown outcome or have no author; the downgrade would rewrite them."
            )
    else:
        op.execute("-- the check for unknown or authorless deliveries skipped: it reads rows and needs a live database")
    op.alter_column(
        _DELIVERY,
        "author_user_id",
        existing_type=GUID(),
        nullable=False,
        existing_comment="Owned by the platform context (User.id); NULL is «automatisch». No DB-level FK.",
        comment=_AUTHOR_COMMENT,
    )
    op.drop_constraint(_STATUS_CHECK, _DELIVERY, type_="check")
    op.create_check_constraint(_STATUS_CHECK, _DELIVERY, enum_check_condition("status", _STATUSES_BEFORE))
