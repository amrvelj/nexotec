"""KAN-1129 PR-2 (ADR-361): the audit_event partial index that served the plate-read limit is gone.

KAN-231's `ix_audit_event_plate_read_actor_created` let the plate-read guard count a user's recent
plate reads. PR-1 deleted the guard; core/9e4c2a7b1f63 drops the index CONCURRENTLY. This proves
the migrated database has no such index, that the downgrade rebuilds it exactly as KAN-231 did,
and that the upgrade after it drops it again (rerunnable: IF EXISTS). The audit rows stay
(append-only, ADR-276): a plate-history row written at the heads survives the downgrade, the
rebuild and the second drop.
"""

import os
import uuid

import pytest
from sqlalchemy import create_engine, text

from tests.migration_support import migrated_copy, run_alembic

pytestmark = pytest.mark.skipif(not os.environ.get("DMS_TEST_DATABASE_URL"), reason="Postgres-only (ADR-011)")

_INDEX = "ix_audit_event_plate_read_actor_created"
_DROP = "9e4c2a7b1f63"
_BEFORE = "7b3e91c4d2a6"


def _indexdef(url: str) -> str | None:
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            return conn.execute(
                text("SELECT indexdef FROM pg_indexes WHERE tablename = 'audit_event' AND indexname = :n"),
                {"n": _INDEX},
            ).scalar_one_or_none()
    finally:
        engine.dispose()


def _audit_rows(url: str, entity_id: uuid.UUID) -> int:
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            return conn.execute(
                text("SELECT count(*) FROM audit_event WHERE entity_id = :e"), {"e": entity_id}
            ).scalar_one()
    finally:
        engine.dispose()


def test_the_plate_read_index_is_gone_at_the_heads_and_a_round_trip_keeps_the_audit_rows():
    with migrated_copy() as url:
        assert _indexdef(url) is None

        entity_id = uuid.uuid4()
        engine = create_engine(url)
        try:
            with engine.begin() as conn:
                conn.execute(
                    text(
                        "INSERT INTO audit_event (id, entity_type, entity_id, action, created_at) "
                        "VALUES (:id, 'vehicle_plate_history', :e, 'plate_read', now())"
                    ),
                    {"id": uuid.uuid4(), "e": entity_id},
                )
        finally:
            engine.dispose()

        run_alembic(url, "downgrade", f"core@{_BEFORE}").expect_ok()
        rebuilt = _indexdef(url)
        assert rebuilt is not None
        assert "(actor_id, created_at)" in rebuilt
        assert "WHERE ((entity_type)::text = 'vehicle_plate_history'::text)" in rebuilt

        run_alembic(url, "upgrade", f"core@{_DROP}").expect_ok()
        assert _indexdef(url) is None
        # Rerunnable: the upgrade's DROP ... IF EXISTS finds nothing and succeeds.
        run_alembic(url, "downgrade", f"core@{_BEFORE}").expect_ok()
        run_alembic(url, "upgrade", "heads").expect_ok()
        assert _indexdef(url) is None

        assert _audit_rows(url, entity_id) == 1
