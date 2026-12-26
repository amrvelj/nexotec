"""KAN-1675: the number range «Gruppe im Werkstattauftrag» (`workshop_job`) is gone. Nothing ever
drew a number from it.

Platform migration `4c7d91e0b6a2`, run for real on a migrated copy: every row of the type goes, a
frozen one included (activation freezes every range at once), each audited on its Betrieb; a row that
has handed out a number stops the migration, which names the count and changes nothing. After it the
CHECK refuses the type, so an instance still running the old code cannot store a row the new code
could not read.
"""

import os
import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.permissions import ModuleCode
from tests.migration_support import migrated_copy, run_alembic
from tests.platform.test_number_ranges import _dealership, _headers

pytestmark = pytest.mark.skipif(not os.environ.get("DMS_TEST_DATABASE_URL"), reason="Postgres-only (ADR-011)")

_BEFORE = "b83d5f0a6e17"
_ROWS = text("SELECT tenant_id, frozen_at FROM number_range WHERE document_type = 'workshop_job'")
_INSERT = text(
    "INSERT INTO number_range (id, tenant_id, document_type, pattern, start_value, yearly_reset, last_value, "
    "frozen_at, version, created_at, updated_at) VALUES (:id, :tenant, :type, :pattern, 1, true, :last, "
    "CASE WHEN :frozen THEN now() END, 1, now(), now())"
)


def _insert(conn, tenant, *, document_type="workshop_job", pattern="WA-{year}-{counter:5}", last=None, frozen=False):
    row_id = uuid.uuid4()
    conn.execute(
        _INSERT,
        {"id": row_id, "tenant": tenant, "type": document_type, "pattern": pattern, "last": last, "frozen": frozen},
    )
    return row_id


@pytest.fixture
def before():
    """A copy one step before the migration, with two Betriebe: its URL, an engine on it, their ids."""

    with migrated_copy() as url:
        run_alembic(url, "downgrade", _BEFORE).expect_ok()
        engine = create_engine(url)
        try:
            with Session(engine) as db:
                ids = [_dealership(db).id for _ in range(2)]
            yield url, engine, ids
        finally:
            engine.dispose()


def test_the_migration_audits_and_deletes_every_row_a_frozen_one_too(before):
    url, engine, (active, onboarding) = before
    with engine.begin() as conn:
        frozen = _insert(conn, active, pattern="GR-{year}-{counter:4}", frozen=True)
        unfrozen = _insert(conn, onboarding)
        _insert(conn, active, document_type="service_order", pattern="SA-{year}-{counter:5}", last=7, frozen=True)
        _insert(conn, active, document_type="invoice", pattern="R-{year}-{counter:6}", frozen=True)

    run = run_alembic(url, "upgrade", "heads").expect_ok()
    assert "KAN-1675: 2 number range(s)" in run.output

    with engine.begin() as conn:
        left = conn.execute(text("SELECT document_type FROM number_range WHERE tenant_id = :t"), {"t": active})
        assert set(left.scalars()) == {"service_order", "invoice"}  # every other range stays, in use or not
        assert conn.execute(_ROWS).all() == []
        audits = conn.execute(
            text("SELECT * FROM audit_event WHERE action = 'number_range_removed' ORDER BY entity_id")
        ).mappings().all()
        assert {(a["entity_type"], a["entity_id"], a["tenant_id"], a["actor_id"], a["after"]) for a in audits} == {
            ("number_range", frozen, active, None, None), ("number_range", unfrozen, onboarding, None, None),
        }
        before_state = {a["entity_id"]: a["before"] for a in audits}
        assert before_state[frozen]["documentType"] == "workshop_job"
        assert before_state[frozen]["pattern"] == "GR-{year}-{counter:4}" and before_state[frozen]["frozenAt"]
        assert before_state[unfrozen]["frozenAt"] is None
    # An instance of the old code can no longer store one: the new code would not load it.
    with pytest.raises(IntegrityError, match="ck_number_range_document_type_enum"), engine.begin() as conn:
        _insert(conn, onboarding)


def test_the_migration_refuses_while_a_row_has_handed_out_a_number(before):
    url, engine, (used, unused) = before
    with engine.begin() as conn:
        _insert(conn, used, last=0, frozen=True)
        _insert(conn, unused, frozen=True)

    run = run_alembic(url, "upgrade", "heads")
    assert run.returncode == 1
    assert "KAN-1675: 1 number range(s) of the type workshop_job have handed out a number" in run.output
    with engine.begin() as conn:
        assert len(conn.execute(_ROWS).all()) == 2
        assert conn.execute(text("SELECT count(*) FROM audit_event WHERE action = 'number_range_removed'")).scalar() == 0


def test_the_downgrade_gives_every_dealer_betrieb_the_range_back(before):
    url, engine, ids = before
    with engine.begin() as conn:
        conn.execute(text("UPDATE dealership SET activated_at = now() WHERE id = :id"), {"id": ids[0]})
    run_alembic(url, "upgrade", "heads").expect_ok()
    run_alembic(url, "downgrade", _BEFORE).expect_ok()
    with engine.begin() as conn:
        rows = {row.tenant_id: row.frozen_at is not None for row in conn.execute(_ROWS)}
        dealers = set(conn.execute(text("SELECT id FROM dealership WHERE kind <> 'platform'")).scalars())
    assert set(rows) == dealers  # never the platform tenant (KAN-221)
    assert rows[ids[0]] is True and rows[ids[1]] is False
    run_alembic(url, "upgrade", "heads").expect_ok()


def test_api_does_not_know_the_type_any_more(client, db_session):
    dealership = _dealership(db_session, modules=(ModuleCode.AFTERSALES,))
    listed = client.get(f"/v1/dealerships/{dealership.id}/number-ranges", headers=_headers(dealership))
    assert "workshop_job" not in [item["documentType"] for item in listed.json()["items"]]
    patched = client.patch(
        f"/v1/dealerships/{dealership.id}/number-ranges/workshop_job", json={"startValue": 5},
        headers={**_headers(dealership), "If-Match": "1"},
    )
    assert patched.status_code == 422, patched.text
