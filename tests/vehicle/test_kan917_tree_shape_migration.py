"""KAN-917: vehicle migration `e366d7069e30` deletes the colour states the
FzKey mismatch stored as finished (`present`, `variant_unknown_at_provider`)
so the next open asks again, and leaves every other state alone — other
details with the same note, other colour notes, other Betriebe's clean loads.

Tests build the schema with ``create_all``, never Alembic, so the migration is
loaded by path and its data step runs against the test schema (the real
`alembic upgrade heads` run, the column included, is `scripts/dev/check`'s
migration lanes).
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import os
import pathlib
import uuid

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from app.vehicle.models.catalogue import Brand, ModelGroup, ModelVariant
from app.vehicle.models.catalogue_mirror import CatalogueDetail, DetailState, VariantDetailState

_VERSIONS = pathlib.Path(__file__).resolve().parents[2] / "alembic" / "versions" / "vehicle"
_postgres_only = pytest.mark.skipif(not os.environ.get("DMS_TEST_DATABASE_URL"), reason="Postgres-only (ADR-011)")


def _load():
    (path,) = sorted(_VERSIONS.glob("e366d7069e30_*.py"))
    spec = importlib.util.spec_from_file_location("kan917_catalogue_tree_shape", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_MIGRATION = _load()
UNKNOWN = "variant_unknown_at_provider"


def _states(engine) -> set[tuple[uuid.UUID, str, str, str | None]]:
    with engine.connect() as conn:
        rows = conn.execute(sa.text("SELECT tenant_id, detail, state, error FROM vehicle_variant_detail_state")).all()
    return {(uuid.UUID(str(tenant)), detail, state, error) for tenant, detail, state, error in rows}


@_postgres_only
def test_the_upgrade_deletes_every_stored_colour_state_variant_unknown_and_nothing_else(db_session, engine):
    brand = Brand(code="t", display_name="Testmarke")
    db_session.add(brand)
    db_session.flush()
    group = ModelGroup(brand_id=brand.id, name="Prüfling")
    db_session.add(group)
    db_session.flush()
    variant = ModelVariant(model_group_id=group.id, name="2.0 TDI", model_year_from=2021)
    other = ModelVariant(model_group_id=group.id, name="1.5 TSI", model_year_from=2021)
    db_session.add_all([variant, other])
    db_session.flush()
    one, two = uuid.uuid4(), uuid.uuid4()
    now = dt.datetime.now(dt.UTC)

    def state(tenant, car, detail, value, error):
        return VariantDetailState(
            tenant_id=tenant, model_variant_id=car.id, detail=detail, state=value, error=error, loaded_at=now
        )

    db_session.add_all([
        state(one, variant, CatalogueDetail.COLOURS, DetailState.PRESENT, UNKNOWN),  # deleted
        state(two, variant, CatalogueDetail.COLOURS, DetailState.PRESENT, UNKNOWN),  # deleted, every Betrieb
        state(one, other, CatalogueDetail.COLOURS, DetailState.PRESENT, None),  # a clean load stays
        state(two, other, CatalogueDetail.COLOURS, DetailState.PRESENT, "ProviderRequestError"),  # another note stays
        state(one, variant, CatalogueDetail.OPTIONS, DetailState.PRESENT, UNKNOWN),  # another detail stays
        state(one, other, CatalogueDetail.OPTIONS, DetailState.UNAVAILABLE, "ProviderTransportError"),
    ])
    db_session.commit()

    def run() -> None:
        with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
            _MIGRATION.delete_mismatched_colour_states()

    kept = {
        (one, "colours", "present", None),
        (two, "colours", "present", "ProviderRequestError"),
        (one, "options", "present", UNKNOWN),
        (one, "options", "unavailable", "ProviderTransportError"),
    }
    run()
    assert _states(engine) == kept
    run()  # a rerun changes nothing
    assert _states(engine) == kept
