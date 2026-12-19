"""KAN-1239 migration ab2382228f1e, run for real on a throwaway Postgres
database: the upgrade adds `integration_connection.tenant_label` and its stamp
and backfills them from the Betrieb's legal name (read, never written); a
platform-scoped connection and one naming no Betrieb keep NULL; the downgrade
drops both columns."""

from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.integration.models.provider import IntegrationProvider
from app.platform.organisation.models.dealership import DealerGroup, Dealership, FranchiseType
from tests.dealership_support import valid_uid
from tests.migration_support import migrated_copy, run_alembic

_BEFORE = "4d8e2b7c9a51"  # the integration head before KAN-1239
_AFTER = "ab2382228f1e"

pytestmark = pytest.mark.skipif(not os.environ.get("DMS_TEST_DATABASE_URL"), reason="Postgres-only (ADR-011)")


def _alembic(url: str, verb: str, revision: str) -> None:
    run_alembic(url, verb, revision).expect_ok()


@pytest.fixture
def scratch_url():
    with migrated_copy() as url:  # at the heads (KAN-1017)
        yield url


def _columns(engine) -> set[str]:
    with engine.connect() as conn:
        return set(
            conn.scalars(
                text("SELECT column_name FROM information_schema.columns WHERE table_name = 'integration_connection'")
            )
        )


def _insert_connection(engine, *, provider_id: uuid.UUID, tenant_id: uuid.UUID | None) -> uuid.UUID:
    connection_id = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO integration_connection (id, provider_id, scope, tenant_id, display_name, environment, "
                "config, enabled, status, version, created_at, updated_at) VALUES (:id, :provider, :scope, :tenant, "
                "'Verbindung', 'production', '{}', true, 'not_configured', 1, now(), now())"
            ),
            {
                "id": connection_id,
                "provider": provider_id,
                "scope": "tenant" if tenant_id is not None else "platform",
                "tenant": tenant_id,
            },
        )
    return connection_id


def test_the_betrieb_label_is_backfilled_and_the_downgrade_drops_it(scratch_url):
    engine = create_engine(scratch_url)
    try:
        # Platform's Betrieb and the provider through today's models, at the heads (neither table
        # moves with the integration chain's downgrade).
        with Session(engine) as session:
            group = DealerGroup(name="Gruppe KAN-1239")
            session.add(group)
            session.flush()
            dealership = Dealership(
                dealer_group_id=group.id, legal_name="Garage Ärni AG", franchise_type=FranchiseType.INDEPENDENT,
                address_street="Bahnhofstrasse", address_house_number="1", address_postal_code="8001",
                address_locality="Zürich", address_canton="ZH", phone="+41441234567", uid=valid_uid(),
            )
            provider = IntegrationProvider(
                provider_code="kan1239_mig", category="marketplace", display_name="KAN-1239", auth_type="password",
                required_secret_slots=[], required_config_keys=[], capability_codes=[],
            )
            session.add_all([dealership, provider])
            session.commit()
            dealership_id, provider_id = dealership.id, provider.id

        _alembic(scratch_url, "downgrade", f"integration@{_BEFORE}")
        assert not {"tenant_label", "tenant_label_refreshed_at"} & _columns(engine)
        tenant = _insert_connection(engine, provider_id=provider_id, tenant_id=dealership_id)
        platform = _insert_connection(engine, provider_id=provider_id, tenant_id=None)
        unknown = _insert_connection(engine, provider_id=provider_id, tenant_id=uuid.uuid4())

        _alembic(scratch_url, "upgrade", f"integration@{_AFTER}")
        assert {"tenant_label", "tenant_label_refreshed_at"} <= _columns(engine)
        with engine.connect() as conn:
            rows = {
                row.id: (row.tenant_label, row.tenant_label_refreshed_at is not None)
                for row in conn.execute(
                    text("SELECT id, tenant_label, tenant_label_refreshed_at FROM integration_connection")
                )
            }
            # Read, never written: the Betrieb is as it was.
            legal_name = conn.scalar(text("SELECT legal_name FROM dealership WHERE id = :id"), {"id": dealership_id})
        assert rows == {tenant: ("Garage Ärni AG", True), platform: (None, False), unknown: (None, False)}
        assert legal_name == "Garage Ärni AG"

        _alembic(scratch_url, "downgrade", f"integration@{_BEFORE}")
        assert not {"tenant_label", "tenant_label_refreshed_at"} & _columns(engine)
    finally:
        engine.dispose()
