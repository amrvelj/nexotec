"""KAN-892 PR-3: the tree's order index under the text sort collation

Every catalogue browse page is ordered model, then version, under
`nexotec_text_sort` (ADR-190), FzKey last. The index PR-2 created
(`ix_vehicle_catalogue_tree_version_order`) is in the default collation and
serves no collated ORDER BY, so it is rebuilt under the collation: same name,
same columns. The table is new and small (only the brands users opened), so
the index is rebuilt in the upgrade's transaction, not CONCURRENTLY. The
downgrade rebuilds it in the default collation.

The collation is the core chain's; it is created here too with the same
`IF NOT EXISTS` statement rather than by a `depends_on` (the pattern of
`7d66324be83a`: whichever chain runs first creates it).

Revision ID: d0850ecf1dd5
Revises: e2df5198b920
Create Date: 2026-12-01 20:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d0850ecf1dd5"
down_revision: str | Sequence[str] | None = "e2df5198b920"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Written out rather than imported: a migration keeps the statements it ran.
_COLLATION = '"nexotec_text_sort"'
_CREATE_COLLATION = (
    f"CREATE COLLATION IF NOT EXISTS {_COLLATION} (provider = icu, locale = 'und-u-ks-level2', deterministic = true)"
)
_INDEX = "ix_vehicle_catalogue_tree_version_order"
_TABLE = "vehicle_catalogue_tree_version"
_COLLATED = f"snapshot_id, model COLLATE {_COLLATION}, version COLLATE {_COLLATION}, fz_key"
_PLAIN = "snapshot_id, model, version, fz_key"


def upgrade() -> None:
    op.execute(_CREATE_COLLATION)
    op.execute(f"DROP INDEX IF EXISTS {_INDEX}")
    op.execute(f"CREATE INDEX {_INDEX} ON {_TABLE} ({_COLLATED})")


def downgrade() -> None:
    op.execute(f"DROP INDEX IF EXISTS {_INDEX}")
    op.execute(f"CREATE INDEX {_INDEX} ON {_TABLE} ({_PLAIN})")
