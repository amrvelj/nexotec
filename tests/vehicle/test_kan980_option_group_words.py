"""KAN-980 (Anto's ruling, 2026-12-04): auto-i-dat names an option's group
with a word — `Aussen`, `Innen`, `Kommunikation`, `Sicherheit`, `Pack` — not
the numeric `Gruppe` code the seed `7c4e9a2b6d13` mapped, so every option of
every car opened on staging filed a gap and stood ungrouped.

Tests build the schema with ``create_all``, never Alembic, so they load the two
migrations by path and run their own steps against the test schema (the real
`alembic upgrade heads` run is `scripts/dev/check`'s migration lanes):

- platform `99538524fba1` adds the canonical value `packages` (Pakete · Packs ·
  Pacchetti · Packages), sorted before every value the list holds;
- vehicle `fe2995ff3d36` seeds the five words for every vehicle kind, resolves
  the open gaps and fills the option groups they left NULL — after it, an
  identAPI `group` word resolves with no gap (the exit criterion).

The seed's constants (Anto's mapping, every target canonical) are asserted in
`test_provider_code_map_seed.py`, beside the seed they extend.
"""

import importlib.util
import os
import uuid
from pathlib import Path

import pytest
from sqlalchemy import select

from app.platform.reference.models.reference_data import ReferenceList, ReferenceValue
from app.vehicle.models.catalogue import ModelVariant, VariantOption
from app.vehicle.models.provider import MappingGap, ProviderCodeMap, VariantProviderCode
from app.vehicle.services.provider import resolve_provider_code
from tests.vehicle.test_vehicle_catalogue_sync import _bare_variant, _seed_reference_list

_VERSIONS = Path(__file__).resolve().parent.parent.parent / "alembic" / "versions"
PROVIDER = "auto_i_dat"
MOCK = "auto_i_dat_mock"
WORDS = {"Aussen": "exterior", "Innen": "interior", "Kommunikation": "infotainment", "Sicherheit": "safety", "Pack": "packages"}

# A migration only ever runs on Postgres (ADR-011); the platform migration's
# tables declare Postgres' UUID type. On the SQLite fast lane these skip.
_postgres_only = pytest.mark.skipif(not os.environ.get("DMS_TEST_DATABASE_URL"), reason="Postgres-only (ADR-011)")


def _load(pattern: str, name: str):
    (path,) = sorted(_VERSIONS.glob(pattern))
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _platform_migration():
    return _load("platform/99538524fba1_*.py", "kan980_platform_packages")


def _vehicle_migration():
    return _load("vehicle/fe2995ff3d36_*.py", "kan980_vehicle_words")


# --- platform: «Pakete», listed first -------------------------------------------------------------------------------


def _option_group_values(db_session) -> dict[str, ReferenceValue]:
    db_session.expire_all()
    rows = db_session.scalars(
        select(ReferenceValue).join(ReferenceList).where(ReferenceList.list_code == "option_group")
    ).all()
    return {row.value_code: row for row in rows}


def _upgrade_platform(db_session) -> bool:
    inserted = _platform_migration().apply(db_session.connection())
    db_session.commit()
    return inserted


def _downgrade_platform(db_session) -> None:
    _platform_migration().revert(db_session.connection())
    db_session.commit()


@_postgres_only
def test_packages_joins_the_list_in_four_languages_before_every_other_value(db_session):
    _seed_reference_list(db_session, "option_group", ("comfort", "safety", "exterior"))
    values = _option_group_values(db_session)
    for order, code in enumerate(("comfort", "safety", "exterior"), start=3):
        values[code].sort_order = order
    values["safety"].label_de = "Sicherheit (von Hand)"
    db_session.commit()

    assert _upgrade_platform(db_session) is True

    values = _option_group_values(db_session)
    packages = values["packages"]
    assert (packages.label_de, packages.label_fr, packages.label_it, packages.label_en) == (
        "Pakete", "Packs", "Pacchetti", "Packages",
    )
    assert packages.active is True
    assert [row.value_code for row in sorted(values.values(), key=lambda row: row.sort_order)] == [
        "packages", "comfort", "safety", "exterior",
    ]
    assert packages.sort_order == 2
    assert values["safety"].label_de == "Sicherheit (von Hand)", "no other row is touched"


@_postgres_only
def test_a_value_an_admin_added_is_left_by_the_upgrade_and_by_the_downgrade(db_session):
    _seed_reference_list(db_session, "option_group", ("comfort", "packages"))
    values = _option_group_values(db_session)
    values["packages"].label_de = "Pakete (von Hand)"
    values["packages"].created_by = uuid.uuid4()  # written through the API: it records its user
    db_session.commit()

    assert _upgrade_platform(db_session) is False
    assert _option_group_values(db_session)["packages"].label_de == "Pakete (von Hand)"

    _downgrade_platform(db_session)
    assert _option_group_values(db_session)["packages"].label_de == "Pakete (von Hand)"


@_postgres_only
def test_the_downgrade_removes_the_value_the_upgrade_wrote(db_session):
    _seed_reference_list(db_session, "option_group", ("comfort",))
    assert _upgrade_platform(db_session) is True

    _downgrade_platform(db_session)
    assert set(_option_group_values(db_session)) == {"comfort"}


@_postgres_only
def test_a_database_without_the_list_still_gets_the_value(db_session):
    _upgrade_platform(db_session)

    assert set(_option_group_values(db_session)) == {"packages"}


# --- vehicle: the code map, the gaps, the options --------------------------------------------------------------------


def _kind(db_session, variant: ModelVariant, kind: str, *, provider: str = PROVIDER) -> None:
    db_session.add(
        VariantProviderCode(
            model_variant_id=variant.id, provider=provider, vehicle_kind=kind, code_group="vehicle_kind",
            provider_code=kind,
        )
    )


def _option(db_session, variant: ModelVariant, code: str, word: str | None, *, group: str | None = None,
            tenant_id: uuid.UUID | None = None) -> VariantOption:
    option = VariantOption(
        tenant_id=tenant_id or uuid.uuid4(), model_variant_id=variant.id, option_code=code, description=code,
        option_group=group, option_group_code=word,
    )
    db_session.add(option)
    return option


def _gap(db_session, word: str, *, kind: str = "01", provider: str = PROVIDER) -> MappingGap:
    gap = MappingGap(provider=provider, vehicle_kind=kind, code_group="option_group", provider_code=word)
    db_session.add(gap)
    return gap


def _apply(db_session):
    result = _vehicle_migration().apply_data(db_session.connection())
    db_session.commit()
    db_session.expire_all()
    return result


@_postgres_only
def test_after_the_seed_every_word_resolves_with_no_gap_under_every_kind(db_session):
    result = _apply(db_session)

    assert result.seeded == 15
    for kind in ("01", "02", "03"):
        for word, value in WORDS.items():
            resolved = resolve_provider_code(
                db_session, provider=PROVIDER, vehicle_kind=kind, code_group="option_group", provider_code=word
            )
            assert resolved is not None and resolved.value_code == value, (kind, word)
    # The numeric `Gruppe` rows of `7c4e9a2b6d13` are not this migration's: none is touched or added.
    assert db_session.scalars(
        select(ProviderCodeMap.provider_code).where(
            ProviderCodeMap.code_group == "option_group", ProviderCodeMap.provider == PROVIDER
        )
    ).all().__len__() == 15


@_postgres_only
def test_the_open_gaps_are_resolved_and_a_word_nobody_maps_stays_open(db_session):
    words = [_gap(db_session, word) for word in WORDS]
    lcv = _gap(db_session, "Pack", kind="02")
    unknown = _gap(db_session, "Sonstiges")
    demo = _gap(db_session, "Aussen", provider=MOCK)
    db_session.commit()

    result = _apply(db_session)

    assert [(gap.resolved, gap.resolved_value_code) for gap in words] == [(True, value) for value in WORDS.values()]
    assert all(gap.resolved_at is not None and gap.resolved_by is None for gap in words), "a system write"
    assert (lcv.resolved, lcv.resolved_value_code) == (True, "packages")
    assert unknown.resolved is False, "a word the ruling does not name stays a gap for an admin"
    assert demo.resolved is False, "the demo provider is not seeded here (scripts/seed_demo_provider_code_map.py)"
    assert result.gaps_resolved == 6

    again = _apply(db_session)
    assert again == (0, 0, 0), "a second run writes nothing"


@_postgres_only
def test_what_the_gaps_left_null_is_filled_in_every_betrieb_and_a_set_group_is_never_overwritten(db_session):
    car = _bare_variant(db_session, "A passenger car")
    _kind(db_session, car, "01")
    motorcycle = _bare_variant(db_session, "A motorcycle")
    _kind(db_session, motorcycle, "03")
    no_kind = _bare_variant(db_session, "No recorded kind")
    one, other = uuid.uuid4(), uuid.uuid4()
    pack = _option(db_session, car, "P1", "Pack", tenant_id=one)
    pack_elsewhere = _option(db_session, car, "P1", "Pack", tenant_id=other)
    outside = _option(db_session, motorcycle, "A1", "Aussen")
    chosen = _option(db_session, car, "S1", "Sicherheit", group="comfort")
    numeric = _option(db_session, car, "N1", "2")
    unknown = _option(db_session, car, "X1", "Sonstiges")
    kindless = _option(db_session, no_kind, "K1", "Innen")
    db_session.commit()

    result = _apply(db_session)

    assert (pack.option_group, pack_elsewhere.option_group, outside.option_group) == ("packages", "packages", "exterior")
    assert chosen.option_group == "comfort", "a set group is never overwritten"
    assert numeric.option_group is None and unknown.option_group is None
    assert kindless.option_group is None, "no recorded vehicle kind: which map row applies is unknown"
    assert result.options_filled == 3


@_postgres_only
def test_an_admins_own_mapping_for_a_word_is_left_alone(db_session):
    db_session.add(
        ProviderCodeMap(
            provider=PROVIDER, vehicle_kind="01", code_group="option_group", provider_code="Pack",
            canonical_list_code="option_group", canonical_value_code="comfort", created_by=uuid.uuid4(),
        )
    )
    db_session.commit()

    result = _apply(db_session)

    assert result.seeded == 14
    resolved = resolve_provider_code(
        db_session, provider=PROVIDER, vehicle_kind="01", code_group="option_group", provider_code="Pack"
    )
    assert resolved is not None and resolved.value_code == "comfort"


@_postgres_only
def test_the_downgrade_takes_away_the_seeds_rows_and_leaves_what_an_admin_mapped(db_session):
    """An admin's row stays — with another value, or with the seed's own value
    (the ticket's «resolve by hand in the meantime»): `created_by` tells them
    apart, and so do the gap it resolved and the option groups it gives."""

    admin = uuid.uuid4()
    car = _bare_variant(db_session)
    _kind(db_session, car, "01")
    filled = _option(db_session, car, "P1", "Pack")
    chosen = _option(db_session, car, "S1", "Sicherheit", group="comfort")
    by_hand = _option(db_session, car, "A1", "Aussen")
    resolved_by_migration = _gap(db_session, "Pack")
    resolved_by_admin = _gap(db_session, "Innen")
    resolved_by_hand_as_seeded = _gap(db_session, "Aussen")
    db_session.add_all(
        [
            ProviderCodeMap(
                provider=PROVIDER, vehicle_kind="01", code_group="option_group", provider_code="Innen",
                canonical_list_code="option_group", canonical_value_code="comfort", created_by=admin,
            ),
            ProviderCodeMap(
                provider=PROVIDER, vehicle_kind="01", code_group="option_group", provider_code="Aussen",
                canonical_list_code="option_group", canonical_value_code="exterior", created_by=admin,
            ),
        ]
    )
    for gap, value in ((resolved_by_admin, "comfort"), (resolved_by_hand_as_seeded, "exterior")):
        gap.resolved, gap.resolved_value_code, gap.resolved_by = True, value, admin
    by_hand.option_group = "exterior"
    db_session.commit()
    migration = _vehicle_migration()
    _apply(db_session)
    assert (filled.option_group, resolved_by_migration.resolved) == ("packages", True)

    migration.revert_data(db_session.connection())
    db_session.commit()
    db_session.expire_all()

    assert filled.option_group is None
    assert chosen.option_group == "comfort"
    assert (resolved_by_migration.resolved, resolved_by_migration.resolved_value_code) == (False, None)
    assert (resolved_by_admin.resolved, resolved_by_admin.resolved_value_code) == (True, "comfort")
    assert (resolved_by_hand_as_seeded.resolved, resolved_by_hand_as_seeded.resolved_value_code) == (True, "exterior")
    assert by_hand.option_group == "exterior", "the admin's row still gives it"
    remaining = db_session.scalars(
        select(ProviderCodeMap.provider_code)
        .where(ProviderCodeMap.code_group == "option_group")
        .order_by(ProviderCodeMap.vehicle_kind, ProviderCodeMap.provider_code)
    ).all()
    assert remaining == ["Aussen", "Innen"], "the admin's rows stay; the seed's are gone"
