"""a connection names its Betrieb (KAN-1239)

`integration_connection.tenant_label` with `tenant_label_refreshed_at`, rule
2's three-column pattern beside `tenant_id`: the platform context's
dealership legal name, copied when a connection is created and refreshed by
the nightly `integration.dealership_labels` job, so the platform grid's
«Betrieb» column sorts on the server. Both nullable: a platform-scoped
connection has no Betrieb.

Existing rows are backfilled from `dealership.legal_name` (read, never
written), as the owner labels were (sales `a4c9e2d7f1b3`, KAN-200); a row
whose Betrieb is not found keeps NULL and the nightly job leaves it alone. The backfill needs a live
database and is skipped offline (the nightly job then fills the labels).

Revision ID: ab2382228f1e
Revises: 4d8e2b7c9a51
Create Date: 2026-12-19 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import context, op
from app.core.types import UTCDateTime

# revision identifiers, used by Alembic.
revision: str = "ab2382228f1e"
down_revision: str | Sequence[str] | None = "4d8e2b7c9a51"
branch_labels: str | Sequence[str] | None = None
# The backfill reads `dealership.legal_name`, which exists once the platform
# chain's rename (b3f7c92a5e1d) has run; the chains have no inherent order,
# so it is made explicit, as the customer chain's d4a1f6c8e3b7 does.
depends_on: str | Sequence[str] | None = ("b3f7c92a5e1d",)


def _backfill() -> None:
    if context.is_offline_mode():
        op.execute(
            "-- KAN-1239 Betrieb label backfill skipped: it reads rows and needs a live database. "
            "The nightly integration.dealership_labels job fills the labels instead."
        )
        return
    op.get_bind().execute(
        sa.text(
            "UPDATE integration_connection c SET tenant_label = d.legal_name, tenant_label_refreshed_at = now() "
            "FROM dealership d WHERE c.tenant_id = d.id AND c.tenant_label IS NULL"
        )
    )


def upgrade() -> None:
    op.add_column("integration_connection", sa.Column("tenant_label", sa.String(length=200), nullable=True))
    op.add_column("integration_connection", sa.Column("tenant_label_refreshed_at", UTCDateTime(), nullable=True))
    _backfill()


def downgrade() -> None:
    op.drop_column("integration_connection", "tenant_label_refreshed_at")
    op.drop_column("integration_connection", "tenant_label")
