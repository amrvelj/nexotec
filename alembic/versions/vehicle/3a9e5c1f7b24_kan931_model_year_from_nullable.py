"""KAN-931: a catalogue variant's unknown start year is NULL, never 0

`vehicle_model_variant.model_year_from` was NOT NULL, so the two writers
(the browsed brand tree, `catalogue_tree.to_master`, and the identAPI parser,
`identapi_parse`) turned the parser's «unknown» back into `0`, and screens
printed «0–2024» or «ab 0». The column becomes nullable and every stored `0`
becomes NULL: no car was built in year 0, so a 0 only ever meant unknown. A
later sync visit now fills it like every other master field (fill-if-NULL,
KAN-83).

Downgrade: NULL is written back as 0 (the encoding it replaced) and the
column is NOT NULL again; nothing is lost.

Revision ID: 3a9e5c1f7b24
Revises: ad364485f17b
Create Date: 2026-12-05 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "3a9e5c1f7b24"
down_revision: str | Sequence[str] | None = "ad364485f17b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("vehicle_model_variant") as batch:
        batch.alter_column("model_year_from", existing_type=sa.Integer(), nullable=True)
    op.execute("UPDATE vehicle_model_variant SET model_year_from = NULL WHERE model_year_from = 0")


def downgrade() -> None:
    op.execute("UPDATE vehicle_model_variant SET model_year_from = 0 WHERE model_year_from IS NULL")
    with op.batch_alter_table("vehicle_model_variant") as batch:
        batch.alter_column("model_year_from", existing_type=sa.Integer(), nullable=False)
