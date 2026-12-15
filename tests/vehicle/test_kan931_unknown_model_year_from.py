"""KAN-931: a catalogue variant whose start year the provider did not give is
stored with `model_year_from` NULL, never 0 — by both writers (the identAPI
parser and the browsed brand tree), through the upsert, and a later visit
that knows the year fills it (fill-if-NULL, KAN-83). Vehicle migration
`3a9e5c1f7b24` turns every stored 0 into NULL; its downgrade writes 0 back.

The migration is loaded by path and run against a database at the heads (a
migrated copy of the test's own, KAN-1122); the real `alembic upgrade heads` run is `scripts/dev/check`'s.
"""

from __future__ import annotations

import importlib.util
import os
import pathlib

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from app.integration.adapters import identapi_parse as parse
from app.vehicle.models.catalogue import Brand, ModelGroup, ModelVariant
from app.vehicle.services import catalogue_sync, catalogue_tree
from tests import identapi_fixtures as fix
from tests.migration_support import engine_for
from tests.vehicle.test_catalogue_tree_cache import KIND_CODE, _tree_row

_VERSIONS = pathlib.Path(__file__).resolve().parents[2] / "alembic" / "versions" / "vehicle"
_postgres_only = pytest.mark.skipif(not os.environ.get("DMS_TEST_DATABASE_URL"), reason="Postgres-only (ADR-011)")


@pytest.fixture()
def engine(engine, request):
    """The migration test runs its upgrade() and downgrade(): DDL. On the shared schema, DDL has
    it rebuilt before the next test (tests/conftest.py), so such a test asks for
    `migrated_database` and runs on a migrated database of its own, emptied as the shared one is
    (KAN-1122); the other tests keep the shared schema."""

    with engine_for(request, engine) as chosen:
        yield chosen


@pytest.fixture()
def migrated_database():
    """Asked for by a test that runs DDL: it runs on a migrated copy (`engine`)."""


def test_the_identapi_parser_reads_a_missing_production_start_as_unknown():
    for start in (None, "000000", "0"):
        variant = parse.parse_variant(fix.catalog_variant(productionStart=start))
        assert variant is not None
        assert variant.model_year_from is None, start


def test_the_brand_tree_reads_a_version_and_model_without_a_start_as_unknown():
    master = catalogue_tree.to_master(
        _tree_row(production_from=None, model_production_year_from=None), brand="Testmarke", vehicle_kind_code=KIND_CODE
    )
    assert master.model_year_from is None


def test_an_unknown_start_is_stored_null_and_a_later_visit_fills_it(db_session):
    unknown = parse.parse_variant(fix.catalog_variant(productionStart=None))
    assert unknown is not None
    variant = catalogue_sync.upsert_model_variant(db_session, provider_code="auto_i_dat", master=unknown)
    db_session.commit()
    db_session.refresh(variant)
    assert variant.model_year_from is None

    known = parse.parse_variant(fix.catalog_variant(productionStart="2020-08"))
    assert known is not None
    catalogue_sync.upsert_model_variant(db_session, provider_code="auto_i_dat", master=known)
    db_session.commit()
    db_session.refresh(variant)
    assert variant.model_year_from == 2020


def _load():
    (path,) = sorted(_VERSIONS.glob("3a9e5c1f7b24_*.py"))
    spec = importlib.util.spec_from_file_location("kan931_model_year_from_nullable", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _years(engine) -> dict[str, int | None]:
    with engine.connect() as conn:
        return dict(conn.execute(sa.text("SELECT name, model_year_from FROM vehicle_model_variant")).all())


@_postgres_only
def test_the_migration_turns_a_stored_zero_into_null_and_back(db_session, engine, migrated_database):
    brand = Brand(code="t931", display_name="Testmarke")
    db_session.add(brand)
    db_session.flush()
    group = ModelGroup(brand_id=brand.id, name="Prüfling")
    db_session.add(group)
    db_session.flush()
    db_session.add_all([
        ModelVariant(model_group_id=group.id, name="unknown", model_year_from=0),
        ModelVariant(model_group_id=group.id, name="known", model_year_from=2019, model_year_to=2023),
    ])
    db_session.commit()
    migration = _load()

    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        migration.upgrade()
    assert _years(engine) == {"unknown": None, "known": 2019}

    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        migration.downgrade()
    assert _years(engine) == {"unknown": 0, "known": 2019}
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        migration.upgrade()  # the schema the rest of the suite expects
