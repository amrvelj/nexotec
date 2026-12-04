"""KAN-980: auto-i-dat's option groups arrive as words — the code map learns them

The identAPI's option `group` (`identapi_parse.parse_options`) carries a word,
not the numeric `Gruppe` code the seed `7c4e9a2b6d13` mapped (`2`, `3`, `5`):
on staging every option of every car opened filed an `option_group` mapping
gap — `Aussen`, `Innen`, `Kommunikation`, `Sicherheit`, `Pack` — and no option
was grouped. Anto's ruling (2026-12-04): Aussen → `exterior`, Innen →
`interior`, Kommunikation → `infotainment`, Sicherheit → `safety`, Pack → the
new canonical value `packages` (platform `99538524fba1`; this migration reads
no platform table, so the two chains may run in either order).

Data only, in this order — plain DML with its constants bound on the
statement, so an offline `--sql` render writes the values (KAN-174):

1. **The five words are seeded for every vehicle kind** (`01`, `02`, `03`) in
   the `auto_i_dat` map, insert-if-absent: a row an admin already wrote for one
   of these keys (staging's gaps can be resolved by hand in the meantime) is
   left alone and reported. The literals are here (ADR-133).
2. **Every open `option_group` gap whose code is now mapped is resolved** to
   the mapped value, with no resolving user (a system write).
3. **What the gaps left NULL is filled**: each stored option whose raw
   `option_group_code` is now mapped for its variant's vehicle kind gets that
   group — `apply_resolved_code_to_option_groups`' rule, for every Betrieb at
   once. A set group is never overwritten. Configuration options keep what
   they copied (a configuration's lines are its own record).

The demo provider (`auto_i_dat_mock`) is not seeded here, as before:
`scripts/seed_demo_provider_code_map.py` copies the real provider's rows.

What this does not do: write an `audit_event`. A resolve in
`/catalogue?tab=mapping-gaps` audits its user; these five are a system write
under Anto's ruling, recorded here and by the deploy's migration log — as
`8e2b6c4f1a97` did.

**Downgrade** removes the seed's rows that no user wrote (`created_by` NULL;
an admin's row, even with the same value, stays — the ticket's «resolve by
hand in the meantime» path). It reopens the gaps resolved with no user onto
those rows, and clears every option group those rows give — those step 3
filled and any a later open or resolve set from the same rows, which without
the row would have stayed NULL. Deliberately lossy: the next open of a car
records the gap again.

Revision ID: fe2995ff3d36
Revises: b7d41e9c2a58
Create Date: 2026-12-04 13:10:00.000000

"""

from collections.abc import Sequence
from typing import NamedTuple

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from alembic import context, op
from app.core.uuid7 import uuid7

# revision identifiers, used by Alembic.
revision: str = "fe2995ff3d36"
down_revision: str | Sequence[str] | None = "b7d41e9c2a58"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PROVIDER = "auto_i_dat"
CODE_GROUP = "option_group"
# Every raw `FzArt` the seed `7c4e9a2b6d13` knows (passenger car, light
# commercial, motorcycle): the identAPI sends the same words for each.
VEHICLE_KINDS: tuple[str, ...] = ("01", "02", "03")

# The identAPI's option `group` word → the canonical `option_group` value (Anto, 2026-12-04).
OPTION_GROUP_BY_WORD: dict[str, str] = {
    "Aussen": "exterior",
    "Innen": "interior",
    "Kommunikation": "infotainment",
    "Sicherheit": "safety",
    "Pack": "packages",
}

SEED_ROWS: list[tuple[str, str, str]] = [
    (kind, word, value) for kind in VEHICLE_KINDS for word, value in OPTION_GROUP_BY_WORD.items()
]

# The mapping a gap's key resolves to, correlated on `vehicle_mapping_gap`.
_MAPPED_VALUE = (
    "SELECT m.canonical_value_code FROM vehicle_provider_code_map AS m"
    " WHERE m.provider = vehicle_mapping_gap.provider AND m.vehicle_kind = vehicle_mapping_gap.vehicle_kind"
    " AND m.code_group = vehicle_mapping_gap.code_group AND m.provider_code = vehicle_mapping_gap.provider_code"
)
# An option's group as its raw code maps for its variant's raw vehicle kind.
_OPTION_GROUP = (
    "SELECT m.canonical_value_code FROM vehicle_variant_provider_code AS k"
    " JOIN vehicle_provider_code_map AS m ON m.provider = k.provider AND m.vehicle_kind = k.provider_code"
    "  AND m.code_group = :code_group AND m.provider_code = vehicle_variant_option.option_group_code"
    " WHERE k.model_variant_id = vehicle_variant_option.model_variant_id AND k.code_group = 'vehicle_kind'"
    "  AND k.provider = :provider"
    " ORDER BY k.provider_code LIMIT 1"
)
# The downgrade's: the same, through a row no user wrote — the seed's.
_SEEDED_OPTION_GROUP = _OPTION_GROUP.replace(" WHERE k.model_variant_id", " AND m.created_by IS NULL WHERE k.model_variant_id")
_SEEDED_MAPPED_VALUE = _MAPPED_VALUE + " AND m.created_by IS NULL"


class Result(NamedTuple):
    seeded: int
    gaps_resolved: int
    options_filled: int


def _statement(sql: str, **extra: object) -> sa.TextClause:
    """The step's constants bound on the statement itself, so an offline
    `--sql` render (`literal_binds`, `alembic/env.py`) writes their values."""

    params = {
        "provider": sa.bindparam("provider", PROVIDER),
        "code_group": sa.bindparam("code_group", CODE_GROUP),
        "words": sa.bindparam("words", list(OPTION_GROUP_BY_WORD), expanding=True),
        **{name: sa.bindparam(name, value) for name, value in extra.items()},
    }
    return sa.text(sql).bindparams(*(param for name, param in params.items() if f":{name}" in sql))


def _run(conn: Connection, sql: str, **extra: object) -> int:
    result = conn.execute(_statement(sql, **extra))
    # Offline (`--sql`) nothing ran: `execute` returns None.
    return result.rowcount if result is not None else 0


def apply_data(conn: Connection) -> Result:
    """The upgrade's three data steps. Takes a connection so the tests can run
    it against the create_all schema without Alembic."""

    seeded = 0
    for kind, word, value in SEED_ROWS:
        seeded += _run(
            conn,
            "INSERT INTO vehicle_provider_code_map (id, provider, vehicle_kind, code_group, provider_code,"
            " canonical_list_code, canonical_value_code, created_at, updated_at)"
            " SELECT CAST(:id AS UUID), :provider, :kind, :code_group, :word, :code_group, :value,"
            " CURRENT_TIMESTAMP, CURRENT_TIMESTAMP"
            " WHERE NOT EXISTS (SELECT 1 FROM vehicle_provider_code_map AS held WHERE held.provider = :provider"
            "  AND held.vehicle_kind = :kind AND held.code_group = :code_group AND held.provider_code = :word)",
            id=str(uuid7()),
            kind=kind,
            word=word,
            value=value,
        )
    gaps_resolved = _run(
        conn,
        "UPDATE vehicle_mapping_gap SET resolved = true, resolved_at = CURRENT_TIMESTAMP,"
        f" resolved_value_code = ({_MAPPED_VALUE}), resolved_by = NULL, updated_at = CURRENT_TIMESTAMP"
        " WHERE provider = :provider AND code_group = :code_group AND NOT resolved"
        f" AND provider_code IN :words AND EXISTS ({_MAPPED_VALUE})",
    )
    options_filled = _run(
        conn,
        f"UPDATE vehicle_variant_option SET option_group = ({_OPTION_GROUP}), updated_at = CURRENT_TIMESTAMP"
        f" WHERE option_group IS NULL AND option_group_code IN :words AND EXISTS ({_OPTION_GROUP})",
    )
    return Result(seeded, gaps_resolved, options_filled)


def revert_data(conn: Connection) -> None:
    """The downgrade's data steps: the seed's rows no user wrote, the gaps
    resolved with no user onto them, and the option groups they give."""

    _run(
        conn,
        "UPDATE vehicle_variant_option SET option_group = NULL, updated_at = CURRENT_TIMESTAMP"
        f" WHERE option_group_code IN :words AND option_group = ({_SEEDED_OPTION_GROUP})",
    )
    _run(
        conn,
        "UPDATE vehicle_mapping_gap SET resolved = false, resolved_at = NULL, resolved_value_code = NULL,"
        " resolved_by = NULL, updated_at = CURRENT_TIMESTAMP"
        " WHERE provider = :provider AND code_group = :code_group AND resolved AND resolved_by IS NULL"
        f" AND provider_code IN :words AND resolved_value_code = ({_SEEDED_MAPPED_VALUE})",
    )
    for kind, word, value in SEED_ROWS:
        _run(
            conn,
            "DELETE FROM vehicle_provider_code_map WHERE provider = :provider AND vehicle_kind = :kind"
            " AND code_group = :code_group AND provider_code = :word"
            " AND canonical_list_code = :code_group AND canonical_value_code = :value AND created_by IS NULL",
            kind=kind,
            word=word,
            value=value,
        )


def _report_held(conn: Connection) -> None:
    """Names each key the seed left alone because an admin had mapped it otherwise."""

    held = conn.execute(
        _statement(
            "SELECT vehicle_kind, provider_code, canonical_list_code, canonical_value_code"
            " FROM vehicle_provider_code_map WHERE provider = :provider AND code_group = :code_group"
            " AND provider_code IN :words ORDER BY vehicle_kind, provider_code"
        )
    )
    for kind, word, list_code, value in held:
        seed = OPTION_GROUP_BY_WORD[word]
        if (list_code, value) != (CODE_GROUP, seed):
            print(f"KAN-980: NOT overwritten — kind {kind} option group {word!r} is mapped to {list_code}/{value} (seed: {seed}).")


def upgrade() -> None:
    result = apply_data(op.get_bind())
    if context.is_offline_mode():
        return
    print(
        f"KAN-980: seeded {result.seeded} of {len(SEED_ROWS)} option-group word rows; resolved "
        f"{result.gaps_resolved} gaps; filled {result.options_filled} options."
    )
    if result.seeded < len(SEED_ROWS):
        _report_held(op.get_bind())


def downgrade() -> None:
    revert_data(op.get_bind())
