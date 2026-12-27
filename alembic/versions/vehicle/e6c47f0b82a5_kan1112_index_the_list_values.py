"""KAN-1112: indexes behind the sorts of the list «Fahrzeuge»

The list orders the cars of one dealer group by one value, no value last, ties by
the car's id. A pair of indexes per value serves both directions from its first
row: `(group_id, <value>, vehicle_id)` and the same with `DESC NULLS LAST`. One
index read backwards serves only one of them, since it puts the cars without a
value first. Words are indexed under the text sort collation (ADR-190), codes and
numbers in their own order.

Each was asked for by the measurement at 200'000 cars (ADR-179; the list sorted
the whole group otherwise). Two more: a partial one answers what every request
asks first, is a row of the group out of date (`refresh_due_on`)?; and one carries
what a search text is looked for in, so a search reads no whole row.

`vehicle_group_vehicle` is read by every list request and written by every change
to a car: each index is built CONCURRENTLY, in an autocommit block, after a DROP
INDEX CONCURRENTLY IF EXISTS so a rerun repairs an INVALID one (ADR-134).

**Downgrade** drops them.

Revision ID: e6c47f0b82a5
Revises: b1d93e7a5c20
Create Date: 2026-12-26 23:45:00.000000

"""

from collections.abc import Sequence

from alembic import op

revision: str = "e6c47f0b82a5"
down_revision: str | Sequence[str] | None = "b1d93e7a5c20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Written out rather than imported: a migration keeps the statements it ran.
_COLLATION = '"nexotec_text_sort"'
_TABLE = "vehicle_group_vehicle"
_DUE = "ix_vehicle_group_vehicle_refresh_due_on"
_SEARCH = "ix_vehicle_group_vehicle_search"
_WORDS = (
    "grid_make", "grid_model", "grid_variant", "grid_ausstattung_codes_sort", "grid_extras_sort",
    "grid_eigenschaften_sort", "grid_provider_ausstattung_sort",
)
_OTHERS = (
    "vehicle_number", "vin", "stammnummer", "type_approval_number", "identifier_kind", "catalogue_match_status",
    "vehicle_status", "first_registration_date", "created_at", "updated_at", "grid_mileage", "grid_plate",
)


def _indexes() -> dict[str, str]:
    """Name -> what it is over."""

    keys = {**{name: f"{name} COLLATE {_COLLATION}" for name in _WORDS}, **{name: name for name in _OTHERS}}
    return {
        _DUE: "(group_id, refresh_due_on) WHERE refresh_due_on IS NOT NULL",
        _SEARCH: "(group_id, vehicle_id) INCLUDE (vin, vehicle_number, catalogue_variant_id)",
        **{f"ix_{_TABLE}_{name}_asc": f"(group_id, {key}, vehicle_id)" for name, key in keys.items()},
        **{f"ix_{_TABLE}_{name}_desc": f"(group_id, {key} DESC NULLS LAST, vehicle_id)" for name, key in keys.items()},
    }


def upgrade() -> None:
    with op.get_context().autocommit_block():
        # The core chain's collation (f2b6d9c4a1e3), created here too rather than depended on, as in 7d66324be83a.
        op.execute(
            f"CREATE COLLATION IF NOT EXISTS {_COLLATION} "
            "(provider = icu, locale = 'und-u-ks-level2', deterministic = true)"
        )
        for name, over in _indexes().items():
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {name}")
            op.execute(f"CREATE INDEX CONCURRENTLY {name} ON {_TABLE} {over}")
        op.execute(f"ANALYZE {_TABLE}")


def downgrade() -> None:
    with op.get_context().autocommit_block():
        for name in _indexes():
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {name}")
