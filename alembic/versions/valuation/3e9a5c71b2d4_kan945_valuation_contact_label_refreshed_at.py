"""KAN-945: valuation.contact_label_refreshed_at

Rule 2's third column for valuation's reference to a contact. Written from
now on by create, «Kontakt zuordnen», the signing's buyer and the
`valuation.contact_merged` consumer. Existing rows keep NULL: when their label
was last read is not known, and no date is invented for it.

Downgrade drops the column; the labels themselves are untouched either way.

Revision ID: 3e9a5c71b2d4
Revises: 07383cd80663
Create Date: 2026-12-04 08:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op
from app.core.types import UTCDateTime

revision: str = "3e9a5c71b2d4"
down_revision: str | Sequence[str] | None = "07383cd80663"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("valuation", sa.Column("contact_label_refreshed_at", UTCDateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("valuation", "contact_label_refreshed_at")
