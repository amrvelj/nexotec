"""KAN-930 + KAN-1309: auto-i-dat's fuel codes 5–8, 11, 14 and gearbox code 2 learn a canonical value

The seed `7c4e9a2b6d13` left these codes out as ambiguous, so every variant
carrying one was stored with `fuel_type` / `transmission` NULL and a mapping
gap: the catalogue showed «—» for every eTSI (mild hybrid) Treibstoff and
every DSG Getriebe, and the car taken in kept both empty (KAN-1309). Anto
settled each code against *Webservice Fahrzeuge* p. 32 (2026-12-24; KAN-930's
«Gas» on 2026-12-15). Our values only — no provider label is copied here:

- Fuel, passenger cars and light commercials (groups 011, 021; kinds 01, 02):
  5 → `gas` (platform `9fb623c63efd`), 6 → `petrol` (a petrol/ethanol car;
  Anto: «Benzin ist okay»), 7, 8, 11, 14 → `hybrid`.
- Fuel, motorcycles (group 111; kind 03): 6 → `petrol`, 7, 8, 11, 14 →
  `hybrid`. Code 5 is diesel there and is already seeded — never gas.
- Gearbox, passenger cars and light commercials (groups 013, 023): 2 →
  `automatic`. The code stands for every automated manual gearbox, DSG
  included (Anto: «Automat»; not chosen: «Halbautomatik», «Doppelkupplung»).
  Motorcycles have no gearbox codes.

Data only: insert-if-absent by natural key, plain DML with its constants
bound on the statement so an offline `--sql` render writes the values. A row
an admin already wrote for one of these keys (resolved in Katalog ›
Mapping-Lücken meanwhile) is left alone and reported. The literals are here
(ADR-133). This migration reads no platform table, so the two chains may run
in either order.

What this does not do: resolve the open gaps or fill what they left NULL.
That is the production resolve, `catalogue_admin.resolve_gap`, which fills the
variants, the provider configurations built from them (never an advisor's
value or a frozen snapshot) and the rest in one audited write — run after the
deploy by `scripts/repair_mapped_mapping_gaps.py --provider auto_i_dat --commit`
(a dry run without `--commit`; README «One-time backfills after a deploy»), or
gap by gap in the queue. A migration cannot call it (it imports no bounded
context), and re-implementing its fill rules in SQL would be a second copy of
them.

**Downgrade** removes the seed's rows that no user wrote (`created_by` NULL);
an admin's row, even with the same value, stays. Gaps already resolved onto
them stay resolved: their values were what Anto ruled.

Revision ID: 20e812c01588
Revises: 5b8e2d4a7c91
Create Date: 2026-12-25 04:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from alembic import context, op
from app.core.uuid7 import uuid7

# revision identifiers, used by Alembic.
revision: str = "20e812c01588"
down_revision: str | Sequence[str] | None = "5b8e2d4a7c91"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PROVIDER = "auto_i_dat"

_CAR_FUEL: dict[str, str] = {"5": "gas", "6": "petrol", "7": "hybrid", "8": "hybrid", "11": "hybrid", "14": "hybrid"}
_MOTORCYCLE_FUEL: dict[str, str] = {"6": "petrol", "7": "hybrid", "8": "hybrid", "11": "hybrid", "14": "hybrid"}
_CAR_GEARBOX: dict[str, str] = {"2": "automatic"}

# (CodeGrpNr, raw FzArt kinds, code_group == canonical list, {code: canonical value}) — Anto, 2026-12-24.
GROUPS: tuple[tuple[str, tuple[str, ...], str, dict[str, str]], ...] = (
    ("011", ("01",), "fuel_type", _CAR_FUEL),
    ("021", ("02",), "fuel_type", _CAR_FUEL),
    ("111", ("03",), "fuel_type", _MOTORCYCLE_FUEL),
    ("013", ("01",), "transmission", _CAR_GEARBOX),
    ("023", ("02",), "transmission", _CAR_GEARBOX),
)

# (vehicle_kind, code_group, provider_code, canonical_value_code); the list is the code_group.
SEED_ROWS: list[tuple[str, str, str, str]] = [
    (kind, code_group, code, value)
    for _group_nr, kinds, code_group, mapping in GROUPS
    for kind in kinds
    for code, value in mapping.items()
]


def _run(conn: Connection, sql: str, **params: object) -> int:
    statement = sa.text(sql).bindparams(*(sa.bindparam(name, value) for name, value in params.items()))
    result = conn.execute(statement)
    # Offline (`--sql`) nothing ran: `execute` returns None.
    return result.rowcount if result is not None else 0


def apply_data(conn: Connection) -> int:
    """Seeds the rows a key does not hold yet. Returns how many it inserted.
    Takes a connection so the tests can run it against the create_all schema
    without Alembic."""

    seeded = 0
    for kind, code_group, code, value in SEED_ROWS:
        seeded += _run(
            conn,
            "INSERT INTO vehicle_provider_code_map (id, provider, vehicle_kind, code_group, provider_code,"
            " canonical_list_code, canonical_value_code, created_at, updated_at)"
            " SELECT CAST(:id AS UUID), :provider, :kind, :code_group, :code, :code_group, :value,"
            " CURRENT_TIMESTAMP, CURRENT_TIMESTAMP"
            " WHERE NOT EXISTS (SELECT 1 FROM vehicle_provider_code_map AS held WHERE held.provider = :provider"
            "  AND held.vehicle_kind = :kind AND held.code_group = :code_group AND held.provider_code = :code)",
            id=str(uuid7()),
            provider=PROVIDER,
            kind=kind,
            code_group=code_group,
            code=code,
            value=value,
        )
    return seeded


def revert_data(conn: Connection) -> None:
    """Deletes the seed's rows that no user wrote; an admin's row stays."""

    for kind, code_group, code, value in SEED_ROWS:
        _run(
            conn,
            "DELETE FROM vehicle_provider_code_map WHERE provider = :provider AND vehicle_kind = :kind"
            " AND code_group = :code_group AND provider_code = :code AND canonical_list_code = :code_group"
            " AND canonical_value_code = :value AND created_by IS NULL",
            provider=PROVIDER,
            kind=kind,
            code_group=code_group,
            code=code,
            value=value,
        )


def held_otherwise(conn: Connection) -> list[tuple[str, str, str, str, str]]:
    """Each seeded key an admin had mapped to another value: (kind, group, code, held value, seed value)."""

    seed = {(kind, code_group, code): value for kind, code_group, code, value in SEED_ROWS}
    rows = conn.execute(
        sa.text(
            "SELECT vehicle_kind, code_group, provider_code, canonical_value_code FROM vehicle_provider_code_map"
            " WHERE provider = :provider AND code_group IN ('fuel_type', 'transmission')"
        ).bindparams(sa.bindparam("provider", PROVIDER))
    )
    return [
        (kind, code_group, code, held, seed[(kind, code_group, code)])
        for kind, code_group, code, held in rows
        if (kind, code_group, code) in seed and held != seed[(kind, code_group, code)]
    ]


def upgrade() -> None:
    seeded = apply_data(op.get_bind())
    if context.is_offline_mode():
        return
    print(f"KAN-930/KAN-1309: seeded {seeded} of {len(SEED_ROWS)} fuel and gearbox code-map rows.")
    for kind, code_group, code, held, value in held_otherwise(op.get_bind()):
        print(f"KAN-930/KAN-1309: NOT overwritten — kind {kind} {code_group} {code} is mapped to {held} (seed: {value}).")


def downgrade() -> None:
    revert_data(op.get_bind())
