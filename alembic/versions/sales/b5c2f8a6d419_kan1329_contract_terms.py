"""KAN-1329 slice B: the contract's warranty and payment line, and the wording each version said

`sales_contract` gains the two standard-text codes the seller picks (`warranty_text_code`,
`payment_text_code`); null is «the Betrieb's default line». `sales_contract_version` gains `terms`:
the four legal texts as that version printed or signed them. Every column is nullable and nothing is
backfilled: a contract signed before this holds no wording, and none is invented for it.

Downgrade drops the three columns.

Revision ID: b5c2f8a6d419
Revises: 7d3b9e1f4a60
Create Date: 2026-12-25 18:05:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b5c2f8a6d419"
down_revision: str | Sequence[str] | None = "7d3b9e1f4a60"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CODE_COMMENT = "Owned by the platform context (StandardText.code). No DB-level FK."


def upgrade() -> None:
    op.add_column(
        "sales_contract", sa.Column("warranty_text_code", sa.String(length=100), nullable=True, comment=_CODE_COMMENT)
    )
    op.add_column(
        "sales_contract", sa.Column("payment_text_code", sa.String(length=100), nullable=True, comment=_CODE_COMMENT)
    )
    op.add_column("sales_contract_version", sa.Column("terms", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("sales_contract_version", "terms")
    op.drop_column("sales_contract", "payment_text_code")
    op.drop_column("sales_contract", "warranty_text_code")
