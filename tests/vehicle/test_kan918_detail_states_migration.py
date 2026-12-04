"""KAN-918: vehicle migration `4c8f1e6b2d70` deletes the tyre and energy-label
states stored as `present` with no note for a variant without a Typenschein —
nothing could have been sent for them — and leaves every other state alone.

Tests build the schema with ``create_all``, never Alembic, so the migration is
loaded by path and its data step runs against the test schema (the real
`alembic upgrade heads` run is `scripts/dev/check`'s migration lanes).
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

from app.vehicle.models.catalogue import Brand, ModelGroup, ModelVariant, TypeApproval, VariantTypeApproval
from app.vehicle.models.catalogue_mirror import CatalogueDetail, DetailState, VariantDetailState

_VERSIONS = pathlib.Path(__file__).resolve().parents[2] / "alembic" / "versions" / "vehicle"
_postgres_only = pytest.mark.skipif(not os.environ.get("DMS_TEST_DATABASE_URL"), reason="Postgres-only (ADR-011)")


def _load():
    (path,) = sorted(_VERSIONS.glob("4c8f1e6b2d70_*.py"))
    spec = importlib.util.spec_from_file_location("kan918_detail_states", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_MIGRATION = _load()


def _states(engine) -> set[tuple[uuid.UUID, uuid.UUID, str, str, str | None]]:
    with engine.connect() as conn:
        rows = conn.execute(
            sa.text("SELECT tenant_id, model_variant_id, detail, state, error FROM vehicle_variant_detail_state")
        ).all()
    return {(uuid.UUID(str(t)), uuid.UUID(str(v)), d, s, e) for t, v, d, s, e in rows}


@_postgres_only
def test_the_upgrade_deletes_clean_tyre_and_label_states_of_cars_without_a_typenschein_and_nothing_else(
    db_session, engine
):
    brand = Brand(code="t", display_name="Testmarke")
    db_session.add(brand)
    db_session.flush()
    group = ModelGroup(brand_id=brand.id, name="Prüfling")
    db_session.add(group)
    db_session.flush()
    bare = ModelVariant(model_group_id=group.id, name="2.0 TDI", model_year_from=2021)
    typed = ModelVariant(model_group_id=group.id, name="1.5 TSI", model_year_from=2021)
    approval = TypeApproval(type_approval_number="1XX001")
    db_session.add_all([bare, typed, approval])
    db_session.flush()
    db_session.add(VariantTypeApproval(model_variant_id=typed.id, type_approval_id=approval.id))
    one, two = uuid.uuid4(), uuid.uuid4()
    now = dt.datetime.now(dt.UTC)

    def state(tenant, car, detail, value, error=None):
        return VariantDetailState(
            tenant_id=tenant, model_variant_id=car.id, detail=detail, state=value, error=error, loaded_at=now
        )

    db_session.add_all([
        state(one, bare, CatalogueDetail.ENERGY_LABEL, DetailState.PRESENT),  # deleted
        state(two, bare, CatalogueDetail.ENERGY_LABEL, DetailState.PRESENT),  # deleted, every Betrieb
        state(one, bare, CatalogueDetail.TYRE_SPECS, DetailState.PRESENT),  # deleted
        state(two, bare, CatalogueDetail.TYRE_SPECS, DetailState.NOT_IN_CONTRACT, "entitlement_absent"),  # stays
        state(one, bare, CatalogueDetail.COLOURS, DetailState.PRESENT),  # another detail stays
        state(one, typed, CatalogueDetail.ENERGY_LABEL, DetailState.PRESENT),  # a car with a Typenschein stays
        state(one, typed, CatalogueDetail.TYRE_SPECS, DetailState.PRESENT, "ProviderRequestError"),  # stays
    ])
    db_session.commit()

    def run() -> None:
        with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
            _MIGRATION.delete_states_without_a_typenschein()

    kept = {
        (two, bare.id, "tyre_specs", "not_in_contract", "entitlement_absent"),
        (one, bare.id, "colours", "present", None),
        (one, typed.id, "energy_label", "present", None),
        (one, typed.id, "tyre_specs", "present", "ProviderRequestError"),
    }
    run()
    assert _states(engine) == kept
    run()  # a rerun changes nothing
    assert _states(engine) == kept
