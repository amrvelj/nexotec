"""location.public_page_code — the code in the address of a location's public page (KAN-1504, ADR-519)

Every location gets a random, unguessable code (slice 10, O-1/O-2): 22 characters of the URL-safe
base64 alphabet, unique across every Betrieb, since the code alone resolves the page. A new location
gets one from the model's default (`new_public_page_code`, `secrets.token_urlsafe(16)`).

The existing rows are given theirs in SQL, so the step renders offline too: the bytes are two
`gen_random_uuid()` (Postgres' strong random source, built in since 13), base64-encoded, made URL-safe
and cut to 22 characters — about 126 random bits. Then the column is NOT NULL and unique.

Downgrade drops the column and its constraint: the codes are gone, and every page address printed with
one stops resolving. It is for a failed deploy only.

Revision ID: 286477e50527
Revises: e3a8c5d2f714
Create Date: 2026-12-28 10:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "286477e50527"
down_revision: str | Sequence[str] | None = "e3a8c5d2f714"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_BACKFILL = """
UPDATE location
SET public_page_code = left(
    translate(
        encode(
            decode(replace(gen_random_uuid()::text, '-', '') || replace(gen_random_uuid()::text, '-', ''), 'hex'),
            'base64'
        ),
        '+/=',
        '-_'
    ),
    22
)
WHERE public_page_code IS NULL
"""


def upgrade() -> None:
    op.add_column("location", sa.Column("public_page_code", sa.String(length=22), nullable=True))
    op.execute(_BACKFILL)
    op.alter_column("location", "public_page_code", existing_type=sa.String(length=22), nullable=False)
    op.create_unique_constraint("uq_location_public_page_code", "location", ["public_page_code"])


def downgrade() -> None:
    op.drop_constraint("uq_location_public_page_code", "location", type_="unique")
    op.drop_column("location", "public_page_code")
