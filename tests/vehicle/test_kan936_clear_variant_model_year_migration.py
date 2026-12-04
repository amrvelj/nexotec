"""KAN-936: vehicle migration `9d3f6a2c8e41` clears `vehicle_model_variant.model_year` (every
value came from a registered car's Vehicle Build row) and touches nothing else of the variant.

Tests build the schema with ``create_all``, never Alembic, so the migration is loaded by path and
its data step runs against the test schema (the real `alembic upgrade heads` run is
`scripts/dev/check`'s migration lanes).
"""

from __future__ import annotations

import importlib.util
import os
import pathlib

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from app.vehicle.models.catalogue import Brand, ModelGroup, ModelVariant

_VERSIONS = pathlib.Path(__file__).resolve().parents[2] / "alembic" / "versions" / "vehicle"
_postgres_only = pytest.mark.skipif(not os.environ.get("DMS_TEST_DATABASE_URL"), reason="Postgres-only (ADR-011)")


def _load():
    (path,) = sorted(_VERSIONS.glob("9d3f6a2c8e41_*.py"))
    spec = importlib.util.spec_from_file_location("kan936_clear_variant_model_year", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@_postgres_only
def test_the_upgrade_clears_every_variants_model_year_and_nothing_else(db_session, engine):
    brand = Brand(code="t936", display_name="Testmarke")
    db_session.add(brand)
    db_session.flush()
    group = ModelGroup(brand_id=brand.id, name="Prüfling")
    db_session.add(group)
    db_session.flush()
    with_year = ModelVariant(model_group_id=group.id, name="2.0 TDI", model_year_from=2021, model_year=2020, ps=150)
    without = ModelVariant(model_group_id=group.id, name="1.5 TSI", model_year_from=2019, model_year_to=2023)
    db_session.add_all([with_year, without])
    db_session.commit()

    with engine.begin() as conn:
        migration = _load()
        context = MigrationContext.configure(conn)
        with Operations.context(context):
            migration.upgrade()

    with engine.connect() as conn:
        rows = {
            name: (model_year, year_from, year_to, ps)
            for name, model_year, year_from, year_to, ps in conn.execute(
                sa.text("SELECT name, model_year, model_year_from, model_year_to, ps FROM vehicle_model_variant")
            )
        }
    assert rows == {"2.0 TDI": (None, 2021, None, 150), "1.5 TSI": (None, 2019, 2023, None)}
