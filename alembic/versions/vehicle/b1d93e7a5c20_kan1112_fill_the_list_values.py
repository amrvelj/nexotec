"""KAN-1112: fills the list values of the cars each dealer group knows

One statement over the rows the revision before this one widened, in a
transaction of its own (`autocommit_block`): the columns were added under an
ACCESS EXCLUSIVE lock, which the rest of this upgrade would otherwise hold
through the whole fill. The SQL is written out, not imported: a migration keeps
what it ran. It is what `app/vehicle/services/list_values.py` said on that day.

Idempotent, so a rerun after a failure is safe. A row this statement misses (one
inserted meanwhile) says «never worked out» and the list works it out live; one
the release before this changed meanwhile is written again by the daily fill
(`app/group_vehicle_fill.py`), which also runs at staging's start.

**Downgrade** does nothing: the values are copies, and the revision before this
one drops their columns.

Revision ID: b1d93e7a5c20
Revises: 4f8a2c6d1e97
Create Date: 2026-12-26 23:05:00.000000

"""

from collections.abc import Sequence

from alembic import context, op

revision: str = "b1d93e7a5c20"
down_revision: str | Sequence[str] | None = "4f8a2c6d1e97"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The core chain's collation (f2b6d9c4a1e3), created here too rather than depended on, as in 7d66324be83a.
_CREATE_COLLATION = (
    'CREATE COLLATION IF NOT EXISTS "nexotec_text_sort" '
    "(provider = icu, locale = 'und-u-ks-level2', deterministic = true)"
)


def _of_list(column: str) -> str:
    """The first value in the text order, and the searchable text, of a JSON list of texts."""

    values = (
        f"json_array_elements_text(CASE WHEN json_typeof(v.{column}) = 'array' THEN v.{column} "
        "ELSE json_build_array() END) AS e(value)"
    )
    return _sort_and_search(column, values)


def _of_object(column: str) -> str:
    values = (
        f"json_each_text(CASE WHEN json_typeof(v.{column}) = 'object' THEN v.{column} "
        "ELSE json_build_object() END) AS e(key, value)"
    )
    return _sort_and_search(column, values)


def _sort_and_search(column: str, values: str) -> str:
    one = "replace(lower(e.value), chr(31), ' ')"
    return (
        f'grid_{column}_sort = (SELECT left(min(e.value COLLATE "nexotec_text_sort"), 200) FROM {values}),\n'
        f"    {column}_search = (SELECT chr(31) || string_agg({one}, chr(31) ORDER BY {one}) || chr(31) FROM {values})"
    )


_FILL = f"""
UPDATE vehicle_group_vehicle AS r SET
    vin = v.vin,
    vehicle_number = v.vehicle_number,
    stammnummer = v.stammnummer,
    type_approval_number = v.type_approval_number,
    identifier_kind = v.identifier_kind,
    catalogue_match_status = v.catalogue_match_status,
    vehicle_status = v.vehicle_status,
    first_registration_date = v.first_registration_date,
    catalogue_variant_id = v.catalogue_variant_id,
    created_at = v.created_at,
    updated_at = v.updated_at,
    grid_make = (
        SELECT b.display_name FROM vehicle_model_variant mv
        JOIN vehicle_model_group mg ON mg.id = mv.model_group_id
        JOIN vehicle_brand b ON b.id = mg.brand_id
        WHERE mv.id = v.catalogue_variant_id
    ),
    grid_model = (
        SELECT mg.name FROM vehicle_model_variant mv
        JOIN vehicle_model_group mg ON mg.id = mv.model_group_id
        WHERE mv.id = v.catalogue_variant_id
    ),
    grid_variant = (SELECT mv.name FROM vehicle_model_variant mv WHERE mv.id = v.catalogue_variant_id),
    grid_mileage = (
        SELECT o.value FROM vehicle_odometer_reading o WHERE o.vehicle_id = v.id
        ORDER BY o.reading_date DESC, o.id DESC LIMIT 1
    ),
    grid_plate = (
        SELECT p.plate FROM vehicle_plate p
        WHERE p.group_id = r.group_id AND p.vehicle_id = v.id
          AND p.valid_from <= t.today AND (p.valid_to IS NULL OR p.valid_to >= t.today)
        ORDER BY p.valid_from DESC, p.id DESC LIMIT 1
    ),
    refresh_due_on = (
        SELECT min(CASE WHEN p.valid_from > t.today THEN p.valid_from ELSE p.valid_to + 1 END)
        FROM vehicle_plate p
        WHERE p.group_id = r.group_id AND p.vehicle_id = v.id
          AND (p.valid_from > t.today OR p.valid_to >= t.today)
    ),
    {_of_list("ausstattung_codes")},
    {_of_list("extras")},
    {_of_list("eigenschaften")},
    {_of_object("provider_ausstattung")}
FROM vehicle_mdm v, (SELECT (now() AT TIME ZONE 'Europe/Zurich')::date AS today) t
WHERE v.id = r.vehicle_id
"""


def upgrade() -> None:
    if context.is_offline_mode():
        op.execute("-- KAN-1112 fill of vehicle_group_vehicle's list values skipped: it needs a live database")
        return
    with op.get_context().autocommit_block():
        op.execute(_CREATE_COLLATION)
        op.execute(_FILL)


def downgrade() -> None:
    """The values are copies; 4f8a2c6d1e97's downgrade drops their columns."""
