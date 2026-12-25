"""KAN-930 + KAN-1309 (Anto, 2026-12-15 and 2026-12-24): auto-i-dat's fuel codes 5, 6, 7, 8, 11, 14 and
gearbox code 2 had no row in the seeded code map (`7c4e9a2b6d13` left them out as ambiguous), so every eTSI
variant was stored without a Treibstoff, every DSG variant without a Getriebe, each with a mapping gap, and the
car taken in kept both empty.

Tests build the schema with ``create_all``, never Alembic, so they load the two migrations by path and run their
own steps against the test schema (the real `alembic upgrade heads` run is `scripts/dev/check`'s migration lanes):

- platform `9fb623c63efd` adds the canonical `fuel_type` value `gas` (Gas · Gaz · Gas · Gas), listed last;
- vehicle `20e812c01588` seeds Anto's rows;
- `scripts/repair_mapped_mapping_gaps.py` (a dry run unless `--commit`) closes the gaps stored before through `catalogue_admin.resolve_gap`,
  filling the variants they left NULL.
"""

import dataclasses
import importlib.util
import os
import uuid
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.audit_model import AuditEvent
from app.integration.adapters.auto_i_dat_mock import MockAutoIDatAdapter
from app.platform.reference.models.reference_data import ReferenceList, ReferenceValue
from app.vehicle.models.catalogue import ModelVariant
from app.vehicle.models.provider import MappingGap, ProviderCodeMap
from app.vehicle.services import catalogue_sync
from app.vehicle.services.provider import resolve_provider_code
from scripts.repair_mapped_mapping_gaps import REASON, render, run
from tests.vehicle.test_provider_code_map_seed import _canonical_values, _seed_migration
from tests.vehicle.test_vehicle_catalogue_sync import _seed_reference_list

_VERSIONS = Path(__file__).resolve().parent.parent.parent / "alembic" / "versions"
PROVIDER = "auto_i_dat"

# A migration only ever runs on Postgres (ADR-011); the platform migration's tables declare Postgres' UUID type.
_postgres_only = pytest.mark.skipif(not os.environ.get("DMS_TEST_DATABASE_URL"), reason="Postgres-only (ADR-011)")

# Anto's rows, written out once more as the test's own literals (kind, code group, code, value).
ANTOS_ROWS = {
    *((kind, "fuel_type", code, value) for kind in ("01", "02") for code, value in (
        ("5", "gas"), ("6", "petrol"), ("7", "hybrid"), ("8", "hybrid"), ("11", "hybrid"), ("14", "hybrid"),
    )),
    *(("03", "fuel_type", code, value) for code, value in (
        ("6", "petrol"), ("7", "hybrid"), ("8", "hybrid"), ("11", "hybrid"), ("14", "hybrid"),
    )),
    ("01", "transmission", "2", "automatic"),
    ("02", "transmission", "2", "automatic"),
}


def _load(pattern: str, name: str):
    (path,) = sorted(_VERSIONS.glob(pattern))
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _platform_migration():
    return _load("platform/9fb623c63efd_*.py", "kan930_platform_gas")


def _vehicle_migration():
    return _load("vehicle/20e812c01588_*.py", "kan1309_vehicle_codes")


def _fuel_values(db_session) -> dict[str, ReferenceValue]:
    db_session.expire_all()
    rows = db_session.scalars(
        select(ReferenceValue).join(ReferenceList, ReferenceList.id == ReferenceValue.list_id).where(
            ReferenceList.list_code == "fuel_type"
        )
    )
    return {row.value_code: row for row in rows}


# --- the constants: Anto's mapping, every target canonical ---------------------------------------------------------


def test_the_seed_is_antos_mapping_and_nothing_else():
    assert set(_vehicle_migration().SEED_ROWS) == ANTOS_ROWS
    assert len(_vehicle_migration().SEED_ROWS) == len(ANTOS_ROWS)


def test_motorcycle_code_5_stays_diesel_and_is_never_gas():
    seed = {(kind, group, code): value for kind, group, code, value in _vehicle_migration().SEED_ROWS}
    assert ("03", "fuel_type", "5") not in seed
    first = {(kind, group, code): value for kind, group, code, _l, value in _seed_migration().SEED_ROWS}
    assert first[("03", "fuel_type", "5")] == "diesel"


def test_no_seeded_key_is_already_mapped_by_the_first_seed():
    first = {(kind, group, code) for kind, group, code, _l, _v in _seed_migration().SEED_ROWS}
    assert not first & {(kind, group, code) for kind, group, code, _v in _vehicle_migration().SEED_ROWS}


def test_every_target_is_a_canonical_value_gas_from_its_platform_migration():
    canonical = _canonical_values()
    canonical["fuel_type"] = canonical["fuel_type"] | {_platform_migration().GAS[0]}
    for kind, group, code, value in _vehicle_migration().SEED_ROWS:
        assert value in canonical[group], (kind, group, code, value)
    assert _platform_migration().GAS == ("gas", "Gas", "Gaz", "Gas", "Gas")


# --- platform: «Gas» joins the list ---------------------------------------------------------------------------------


def test_gas_joins_the_fuel_list_in_four_languages_after_every_other_value(db_session):
    _seed_reference_list(db_session, "fuel_type", ("petrol", "diesel", "hydrogen"))
    values = _fuel_values(db_session)
    for order, code in enumerate(("petrol", "diesel", "hydrogen"), start=1):
        values[code].sort_order = order
    db_session.commit()

    assert _platform_migration().apply(db_session.connection()) is True
    db_session.commit()

    values = _fuel_values(db_session)
    gas = values["gas"]
    assert (gas.label_de, gas.label_fr, gas.label_it, gas.label_en) == ("Gas", "Gaz", "Gas", "Gas")
    assert gas.active is True
    assert gas.sort_order == 4
    assert _platform_migration().apply(db_session.connection()) is False, "a second run adds nothing"


@_postgres_only
def test_the_downgrade_removes_only_the_value_the_upgrade_wrote(db_session):
    _seed_reference_list(db_session, "fuel_type", ("petrol",))
    _platform_migration().apply(db_session.connection())
    db_session.commit()

    _platform_migration().revert(db_session.connection())
    db_session.commit()
    assert set(_fuel_values(db_session)) == {"petrol"}

    values = _fuel_values(db_session)
    db_session.add(
        ReferenceValue(
            list_id=values["petrol"].list_id, value_code="gas", label_de="Gas (von Hand)", label_fr="Gaz",
            label_it="Gas", label_en="Gas", created_by=uuid.uuid4(),
        )
    )
    db_session.commit()
    assert _platform_migration().apply(db_session.connection()) is False
    _platform_migration().revert(db_session.connection())
    db_session.commit()
    assert _fuel_values(db_session)["gas"].label_de == "Gas (von Hand)", "an admin's value stays"


# --- vehicle: the reproduction, then the seed and the resolve --------------------------------------------------------


def _store_golf_etsi_dsg(db_session, fz_key: str) -> ModelVariant:
    """A variant as identification would store it from the real provider: fuel code 11 (an eTSI mild
    hybrid) and gearbox code 2 (DSG), a passenger car."""

    master = MockAutoIDatAdapter().fetch_variant("FZ100001")
    assert master is not None
    master = dataclasses.replace(master, fz_key=fz_key, vehicle_kind_code="01", fuel_type_code="11", transmission_code="2")
    variant = catalogue_sync.upsert_model_variant(db_session, provider_code=PROVIDER, master=master)
    db_session.commit()
    return variant


def _catalogue(db_session) -> None:
    _seed_migration()._seed(db_session.connection())
    db_session.commit()
    present = set(db_session.scalars(select(ReferenceList.list_code)))
    for list_code, values in sorted(_canonical_values().items()):
        if list_code not in present:
            _seed_reference_list(db_session, list_code, tuple(sorted(values)))
    _platform_migration().apply(db_session.connection())
    db_session.commit()


def _open_gaps(db_session) -> set[tuple[str, str, str]]:
    db_session.expire_all()
    return {
        (gap.vehicle_kind, gap.code_group, gap.provider_code)
        for gap in db_session.scalars(
            select(MappingGap).where(MappingGap.provider == PROVIDER, MappingGap.resolved.is_(False))
        )
    }


@_postgres_only
def test_before_the_seed_an_etsi_dsg_car_has_no_fuel_and_no_gearbox(db_session):
    """The bug as found on staging (S-000006, «1.5 eTSI Style DSG»)."""

    _catalogue(db_session)
    variant = _store_golf_etsi_dsg(db_session, "KAN1309-A")

    assert (variant.fuel_type, variant.transmission) == (None, None)
    assert {("01", "fuel_type", "11"), ("01", "transmission", "2")} <= _open_gaps(db_session)


@_postgres_only
def test_after_the_seed_a_new_etsi_dsg_car_is_a_hybrid_with_an_automatic_and_files_no_gap(db_session):
    _catalogue(db_session)
    assert _vehicle_migration().apply_data(db_session.connection()) == len(ANTOS_ROWS)
    db_session.commit()

    variant = _store_golf_etsi_dsg(db_session, "KAN1309-B")

    assert (variant.fuel_type, variant.transmission) == ("hybrid", "automatic")
    assert not {("01", "fuel_type", "11"), ("01", "transmission", "2")} & _open_gaps(db_session)
    for kind, group, code, value in ANTOS_ROWS:
        resolved = resolve_provider_code(
            db_session, provider=PROVIDER, vehicle_kind=kind, code_group=group, provider_code=code
        )
        assert resolved is not None and resolved.value_code == value, (kind, group, code)


def _stored_before_the_seed(db_session) -> ModelVariant:
    _catalogue(db_session)
    before = _store_golf_etsi_dsg(db_session, "KAN1309-C")
    assert (before.fuel_type, before.transmission) == (None, None)
    _vehicle_migration().apply_data(db_session.connection())
    db_session.commit()
    return before


def _fuel_and_gearbox(db_session, variant: ModelVariant) -> tuple[str | None, str | None]:
    db_session.expire_all()
    row = db_session.get(ModelVariant, variant.id)
    return row.fuel_type, row.transmission


@_postgres_only
def test_the_scripts_dry_run_reports_what_it_would_resolve_and_writes_nothing(db_session):
    before = _stored_before_the_seed(db_session)

    report = run(db_session.get_bind(), provider=PROVIDER, commit=False)

    assert {(r.vehicle_kind, r.code_group, r.provider_code, r.value_code, r.variants_filled) for r in report.resolved} == {
        ("01", "fuel_type", "11", "hybrid", 1), ("01", "transmission", "2", "automatic", 1),
    }
    assert report.refused == []
    assert render(PROVIDER, report, committed=False).startswith("DRY RUN — nothing written")
    assert _fuel_and_gearbox(db_session, before) == (None, None)
    assert {("01", "fuel_type", "11"), ("01", "transmission", "2")} <= _open_gaps(db_session)
    assert db_session.scalars(select(AuditEvent).where(AuditEvent.entity_type == "vehicle_mapping_gap")).all() == []


@_postgres_only
def test_the_cars_stored_before_are_filled_when_the_script_resolves_their_gaps(db_session):
    before = _stored_before_the_seed(db_session)

    report = run(db_session.get_bind(), provider=PROVIDER, commit=True)

    assert (len(report.resolved), len(report.refused)) == (2, 0)
    assert _fuel_and_gearbox(db_session, before) == ("hybrid", "automatic")
    assert not {("01", "fuel_type", "11"), ("01", "transmission", "2")} & _open_gaps(db_session)
    audit = db_session.scalars(select(AuditEvent).where(AuditEvent.entity_type == "vehicle_mapping_gap")).all()
    assert {(a.action, a.actor_id, a.reason) for a in audit} == {("resolve", None, REASON)}
    again = run(db_session.get_bind(), provider=PROVIDER, commit=True)
    assert (again.resolved, again.refused) == ([], []), "a second run resolves nothing"


@_postgres_only
def test_an_admins_own_row_for_a_seeded_key_is_left_by_the_seed_and_by_its_downgrade(db_session):
    _catalogue(db_session)
    db_session.add(
        ProviderCodeMap(
            provider=PROVIDER, vehicle_kind="01", code_group="fuel_type", provider_code="6",
            canonical_list_code="fuel_type", canonical_value_code="hybrid", created_by=uuid.uuid4(),
        )
    )
    db_session.commit()
    migration = _vehicle_migration()

    assert migration.apply_data(db_session.connection()) == len(ANTOS_ROWS) - 1
    assert migration.held_otherwise(db_session.connection()) == [("01", "fuel_type", "6", "hybrid", "petrol")]
    migration.revert_data(db_session.connection())
    db_session.commit()

    left = db_session.scalars(
        select(ProviderCodeMap).where(
            ProviderCodeMap.provider == PROVIDER, ProviderCodeMap.code_group.in_(("fuel_type", "transmission"))
        )
    ).all()
    first = {(k, g, c) for k, g, c, _l, _v in _seed_migration().SEED_ROWS if g in ("fuel_type", "transmission")}
    assert {(r.vehicle_kind, r.code_group, r.provider_code) for r in left} == first | {("01", "fuel_type", "6")}
