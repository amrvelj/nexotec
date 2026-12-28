"""KAN-1566: when, by whom and how the trade-in of a contract was noted as received

`sales_contract.trade_in_received_at`, `_by`, `_by_label` and `_source` (`seller`, `handover`,
`invoice_request`). «Rechnung anfordern» notes the trade-in at the latest, so a confirmed contract with
a trade-in whose invoice was requested before this migration gets the request's time and requester.
Every other row stays empty. Publishes no fact.

Downgrade drops the four columns; what was noted is lost.

Revision ID: c8f1e6a3b742
Revises: b7d2f0a95c14
Create Date: 2026-12-28 22:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

import app.core.types
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c8f1e6a3b742"
down_revision: str | Sequence[str] | None = "b7d2f0a95c14"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SOURCES = "\"trade_in_received_source\" IN ('seller', 'handover', 'invoice_request')"


def upgrade() -> None:
    op.add_column("sales_contract", sa.Column("trade_in_received_at", app.core.types.UTCDateTime(), nullable=True))
    op.add_column(
        "sales_contract",
        sa.Column(
            "trade_in_received_by",
            app.core.types.GUID(),
            nullable=True,
            comment="Owned by the platform context (User). No DB-level FK.",
        ),
    )
    op.add_column("sales_contract", sa.Column("trade_in_received_by_label", sa.String(length=200), nullable=True))
    op.add_column("sales_contract", sa.Column("trade_in_received_source", sa.String(length=16), nullable=True))
    op.create_check_constraint("ck_sales_contract_trade_in_received_source_enum", "sales_contract", _SOURCES)
    op.execute(
        sa.text(
            "UPDATE sales_contract SET trade_in_received_at = invoice_requested_at, "
            "trade_in_received_by = invoice_requested_by, trade_in_received_by_label = invoice_requested_by_label, "
            "trade_in_received_source = 'invoice_request' "
            "WHERE status = 'confirmed' AND invoice_requested_at IS NOT NULL AND legacy_transaction_id IS NULL "
            "AND (trade_in_vehicle_id IS NOT NULL OR trade_in_configuration_id IS NOT NULL "
            "OR COALESCE(trade_in_vin, '') <> '')"
        )
    )


def downgrade() -> None:
    op.drop_constraint("ck_sales_contract_trade_in_received_source_enum", "sales_contract", type_="check")
    op.drop_column("sales_contract", "trade_in_received_source")
    op.drop_column("sales_contract", "trade_in_received_by_label")
    op.drop_column("sales_contract", "trade_in_received_by")
    op.drop_column("sales_contract", "trade_in_received_at")
