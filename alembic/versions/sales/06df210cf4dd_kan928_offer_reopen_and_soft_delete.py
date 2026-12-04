"""KAN-928 PR-2: an offer reopens to the status it was cancelled from and can be soft-deleted

FR-S-10 «Wieder öffnen» / «Löschen». Two nullable columns on `sales_offer`, no data
step: an offer cancelled before this revision has no `status_before_cancel` and reopens
as a draft; no offer is deleted yet.

Revision ID: 06df210cf4dd
Revises: ae3316b2cf48
Create Date: 2026-12-04 14:08:20.051883

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.core.enum_type import enum_check_condition, enum_check_name

# revision identifiers, used by Alembic.
revision: str = "06df210cf4dd"
down_revision: str | Sequence[str] | None = "ae3316b2cf48"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# OfferStatus's values on the day of this revision (ADR-133: literals, never the enum).
_OFFER_STATUSES = ["draft", "open", "cancelled"]
_CHECK = enum_check_name("sales_offer", "status_before_cancel")


def upgrade() -> None:
    op.add_column("sales_offer", sa.Column("status_before_cancel", sa.String(length=16), nullable=True))
    op.create_check_constraint(_CHECK, "sales_offer", enum_check_condition("status_before_cancel", _OFFER_STATUSES))
    op.add_column("sales_offer", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("sales_offer", "deleted_at")
    op.drop_constraint(_CHECK, "sales_offer", type_="check")
    op.drop_column("sales_offer", "status_before_cancel")
