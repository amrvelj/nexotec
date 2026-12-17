"""KAN-933: integration migration `31449b2feb14` deletes, once, the probed
`granted = false` rows of `pneu`, `energielabel` and `ident_basis` on
auto-i-dat connections (Anto, 2026-12-15, Q1 A) — and nothing else: `vin`, a
granted row, a declared row, another provider's row stay.

Tests build the schema with ``create_all``, never Alembic, so the migration is
loaded by path and its data step runs against the test schema (the table it
creates and the real `alembic upgrade heads` run are `scripts/dev/check`'s
migration lanes).
"""

from __future__ import annotations

import importlib.util
import os
import pathlib
import uuid

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from app.core.base import utcnow
from app.integration.models.connection import ConnectionEnvironment
from app.integration.models.entitlement import EntitlementSource, IntegrationEntitlement
from app.integration.models.provider import IntegrationProvider
from app.integration.schemas.connection import ConnectionCreate
from app.integration.services import connections as connection_service

_VERSIONS = pathlib.Path(__file__).resolve().parents[2] / "alembic" / "versions" / "integration"
_postgres_only = pytest.mark.skipif(not os.environ.get("DMS_TEST_DATABASE_URL"), reason="Postgres-only (ADR-011)")


def _load():
    (path,) = sorted(_VERSIONS.glob("31449b2feb14_*.py"))
    spec = importlib.util.spec_from_file_location("kan933_entitlement_reset", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_MIGRATION = _load()


def _provider(db_session, provider_code: str) -> IntegrationProvider:
    provider = IntegrationProvider(
        provider_code=provider_code, category="vehicle_data", display_name=provider_code, auth_type="none",
        required_secret_slots=[], capability_codes=["ident_basis", "pneu", "energielabel", "vin"],
    )
    db_session.add(provider)
    db_session.commit()
    return provider


def _connection(db_session, provider: IntegrationProvider):
    return connection_service.create_connection(
        db_session, tenant_id=uuid.uuid4(),
        data=ConnectionCreate(
            provider_id=provider.id, display_name=provider.display_name, environment=ConnectionEnvironment.SANDBOX
        ),
        actor_id=uuid.uuid4(),
    )


def _rows(engine) -> set[tuple[uuid.UUID, str, bool, str]]:
    with engine.connect() as conn:
        rows = conn.execute(
            sa.text("SELECT connection_id, capability_code, granted, source FROM integration_entitlement")
        ).all()
    return {(uuid.UUID(str(c)), code, granted, source) for c, code, granted, source in rows}


@_postgres_only
def test_the_upgrade_resets_the_probed_refusals_of_tyres_energy_label_and_basis_on_auto_i_dat_only(db_session, engine):
    autoi_provider = _provider(db_session, "auto_i_dat")
    autoi, declared = _connection(db_session, autoi_provider), _connection(db_session, autoi_provider)
    mock = _connection(db_session, _provider(db_session, "auto_i_dat_mock"))

    def row(connection, code, granted, source=EntitlementSource.PROBED):
        return IntegrationEntitlement(
            connection_id=connection.id, capability_code=code, granted=granted, source=source, checked_at=utcnow()
        )

    db_session.add_all([
        row(autoi, "pneu", False),  # deleted
        row(autoi, "energielabel", False),  # deleted
        row(autoi, "ident_basis", False),  # deleted
        row(autoi, "vin", False),  # stays: ADR-113, VIN queries are off in the test licence
        row(autoi, "ausstattung", True),  # stays: granted
        row(mock, "pneu", False),  # stays: another provider
        row(mock, "energielabel", True),
        row(declared, "pneu", False, EntitlementSource.DECLARED),  # stays: a person's statement
        row(declared, "energielabel", False, EntitlementSource.DECLARED),
        row(declared, "ident_basis", False, EntitlementSource.DECLARED),
    ])
    db_session.commit()

    def run() -> None:
        with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
            _MIGRATION.reset_probed_refusals()

    kept = {
        (autoi.id, "vin", False, "probed"),
        (autoi.id, "ausstattung", True, "probed"),
        (mock.id, "pneu", False, "probed"),
        (mock.id, "energielabel", True, "probed"),
        (declared.id, "pneu", False, "declared"),
        (declared.id, "energielabel", False, "declared"),
        (declared.id, "ident_basis", False, "declared"),
    }
    run()
    assert _rows(engine) == kept
    run()  # a rerun changes nothing
    assert _rows(engine) == kept


def test_the_migration_descends_from_the_integration_head_it_was_written_on():
    assert _MIGRATION.down_revision == "cadf5edfcc3f"
