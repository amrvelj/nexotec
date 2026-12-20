"""KAN-461 PR-4d: the stored tree keeps each version's latest list price

The catalogue grid sorts and filters by the list price the row shows before a
car is opened: the tree's latest model year's price (`catalogue_tree.latest_price`,
Anto 2026-12-01). Read out of the JSON price history for every row of a brand's
tree, that took 0.5-2.4 s at ten times a large brand (the measurement in
`scripts/measure_catalogue_grid_performance.py`); kept beside the history when the
tree is stored, it sorts and filters like any number.

`latest_list_price` is nullable (a version without a price has none). The
backfill reads the history of the rows stored so far with the rules
`latest_price` applies: a whole year, a positive whole price, the highest year
first, then the highest price. It reads rows, so it is skipped offline (the next
fetch of a brand stores it anyway); the table holds only the brands users opened.

Revision ID: 5b8e2d4a7c91
Revises: ac7b26e881bd
Create Date: 2026-12-19 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op

# revision identifiers, used by Alembic.
revision: str = "5b8e2d4a7c91"
down_revision: str | Sequence[str] | None = "ac7b26e881bd"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "vehicle_catalogue_tree_version"
_BACKFILL = f"""
UPDATE {_TABLE} AS v SET latest_list_price = (
    SELECT (e->>'price')::bigint
    FROM json_array_elements(v.catalogue_prices::json) AS e
    WHERE json_typeof(e) = 'object'
      AND json_typeof(e->'year') = 'number' AND (e->>'year') ~ '^[0-9]{{1,9}}$'
      AND json_typeof(e->'price') = 'number' AND (e->>'price') ~ '^[0-9]{{1,15}}$'
      AND CASE WHEN (e->>'price') ~ '^[0-9]{{1,15}}$' THEN (e->>'price')::bigint END > 0
    ORDER BY (e->>'year')::int DESC, (e->>'price')::bigint DESC
    LIMIT 1
)
WHERE json_typeof(v.catalogue_prices::json) = 'array'
"""


def upgrade() -> None:
    op.add_column(_TABLE, sa.Column("latest_list_price", sa.BigInteger(), nullable=True))
    if context.is_offline_mode():
        op.execute("-- latest_list_price backfill skipped: it reads rows and needs a live database")
    elif op.get_bind().dialect.name == "postgresql":
        op.execute(_BACKFILL)


def downgrade() -> None:
    op.drop_column(_TABLE, "latest_list_price")
