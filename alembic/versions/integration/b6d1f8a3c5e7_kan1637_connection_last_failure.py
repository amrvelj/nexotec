"""KAN-1637 (ADR-NEW-1637): why a connection's last test failed, as its kind.

`integration_connection.last_failure` beside `last_error`: the dealer's screen
says what failed and what to do from the kind, `last_error` (our technical
words) is for Nexotec staff. NULL while the last test passed, before any test,
and on a failure from before this revision, whose kind nobody recorded: that
one is not guessed from its text, the next test states it.

The downgrade drops the column: the kind is written by every test, nothing else
is lost.

Revision ID: b6d1f8a3c5e7
Revises: e4b7c2d9a6f1
Create Date: 2026-12-27 23:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op
from app.core.enum_type import enum_check_condition, enum_check_name

# revision identifiers, used by Alembic.
revision: str = "b6d1f8a3c5e7"
down_revision: str | Sequence[str] | None = "e4b7c2d9a6f1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CONNECTION = "integration_connection"
_CHECK = enum_check_name(_CONNECTION, "last_failure")
_KINDS = [
    "credentials_refused",
    "user_limit_reached",
    "account_limit_reached",
    "setup_incomplete",
    "member_required",
    "request_declined",
    "details_not_recognised",
    "no_answer",
    "paused",
    "test_access_only",
    "switched_off",
    "other",
]


def upgrade() -> None:
    op.add_column(_CONNECTION, sa.Column("last_failure", sa.String(length=32), nullable=True))
    op.create_check_constraint(_CHECK, _CONNECTION, enum_check_condition("last_failure", _KINDS))


def downgrade() -> None:
    op.drop_constraint(_CHECK, _CONNECTION, type_="check")
    op.drop_column(_CONNECTION, "last_failure")
