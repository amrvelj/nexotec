"""KAN-1012 (Anto's yes of 5.12.2026, option A; ADR-276, ADR-121): the audit log refuses
changes in the database too.

A raw UPDATE or DELETE on `audit_event`, past every service, is refused. The one rewrite
ADR-121 allows, `redact_audit_values`, still works: it holds the door `audit_redaction` open
for its own flush, and even then only `before` and `after` may change. Proved with raw SQL on
the test schema and on a database migrated to the heads. Postgres only: the SQLite lane carries
no trigger (rule 9).
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.append_only import DOORS, REFUSED_SQLSTATE, REFUSING_TABLES, door_opened, refuse_changes_sql
from app.core.audit import REDACTED, record_audit_event, redact_audit_values
from app.core.audit_model import AUDIT_REDACTION_DOOR, AuditEvent
from tests.append_only_support import assert_delete_refused, assert_update_refused
from tests.migration_support import migrated_copy
from tests.postgres_only import POSTGRES_SQL


def _row(db: Session, **after: object) -> AuditEvent:
    event = record_audit_event(
        db, entity_type="kan1012_probe", entity_id=uuid.uuid4(), tenant_id=uuid.uuid4(), action="update",
        actor_id=None, before={"vin": "OLD", "note": "kept"}, after=after or {"vin": "NEW"}, reason="probe",
    )
    db.commit()
    return event


def _setting(db: Session) -> str | None:
    return db.execute(text("SELECT current_setting(:name, true)"), {"name": "nexotec.door_audit_redaction"}).scalar()


def test_the_audit_log_is_declared_with_its_door():
    assert REFUSING_TABLES["audit_event"] == ("before", "after")
    assert DOORS["audit_event"] == AUDIT_REDACTION_DOOR == "audit_redaction"


def test_a_door_needs_columns_to_open_and_is_read_from_the_transactions_setting():
    with pytest.raises(ValueError):
        refuse_changes_sql("probe", door="probe_door")
    with pytest.raises(ValueError):
        refuse_changes_sql("probe", updatable_columns=["open"], door="probe; DROP")
    function = refuse_changes_sql("probe", updatable_columns=["open"], door="probe_door")[0]
    assert "current_setting('nexotec.door_probe_door', true)" in function
    assert "TG_OP = 'DELETE'" in function  # a DELETE is refused whatever the door


@POSTGRES_SQL
def test_a_raw_update_or_delete_of_an_audit_row_is_refused(engine, db_session):
    row = _row(db_session)
    assert_update_refused(engine, "audit_event", row.id, "reason", "rewritten")
    assert_update_refused(engine, "audit_event", row.id, "action", "delete")
    assert_delete_refused(engine, "audit_event", row.id)
    # the payload too: without the door open, `before`/`after` are never changed either
    with engine.connect() as connection:
        with pytest.raises(DBAPIError) as raised:
            connection.execute(text("UPDATE audit_event SET after = NULL WHERE id = :id"), {"id": row.id})
        connection.rollback()
    assert getattr(raised.value.orig, "sqlstate", None) == REFUSED_SQLSTATE


@POSTGRES_SQL
def test_with_the_door_open_only_the_payload_may_change(engine, db_session):
    row = _row(db_session)
    with Session(engine) as session:
        with door_opened(session, AUDIT_REDACTION_DOOR), pytest.raises(DBAPIError) as raised:
            session.execute(text("UPDATE audit_event SET reason = 'x' WHERE id = :id"), {"id": row.id})
        assert getattr(raised.value.orig, "sqlstate", None) == REFUSED_SQLSTATE
        session.rollback()
        with door_opened(session, AUDIT_REDACTION_DOOR):
            session.execute(text("UPDATE audit_event SET after = NULL WHERE id = :id"), {"id": row.id})
            with pytest.raises(DBAPIError):  # a DELETE stays refused through the door
                session.execute(text("DELETE FROM audit_event WHERE id = :id"), {"id": row.id})
        session.rollback()


@POSTGRES_SQL
def test_the_redaction_still_works_and_closes_the_door_behind_it(engine, db_session):
    row = _row(db_session, vin="NEW", note="seen")
    touched = redact_audit_values(
        db_session, entity_type="kan1012_probe", entity_id=row.entity_id, tenant_id=row.tenant_id,
        keys=frozenset({"vin"}), actor_id=None, reason="retention",
    )
    assert touched == 1
    assert _setting(db_session) == ""  # closed again in the same transaction
    with pytest.raises(DBAPIError) as raised:  # so a raw rewrite after it is refused
        db_session.execute(text("UPDATE audit_event SET reason = 'x' WHERE id = :id"), {"id": row.id})
    assert getattr(raised.value.orig, "sqlstate", None) == REFUSED_SQLSTATE
    db_session.rollback()
    redact_audit_values(
        db_session, entity_type="kan1012_probe", entity_id=row.entity_id, tenant_id=row.tenant_id,
        keys=frozenset({"vin"}), actor_id=None, reason="retention",
    )
    db_session.commit()
    db_session.expire_all()
    stored = db_session.get(AuditEvent, row.id)
    assert stored.before == {"vin": REDACTED, "note": "kept"} and stored.after == {"vin": REDACTED, "note": "seen"}
    assert (stored.reason, stored.action) == ("probe", "update")  # nothing else moved


@POSTGRES_SQL
def test_the_door_closes_when_its_block_raises(engine):
    with Session(engine) as session:
        with pytest.raises(LookupError), door_opened(session, AUDIT_REDACTION_DOOR):
            assert _setting(session) == "open"
            raise LookupError
        assert _setting(session) == ""
        session.rollback()


@POSTGRES_SQL
def test_the_migrated_trigger_is_the_models_trigger(engine):
    """The migration writes the door as a literal (ADR-133); its function must be the one the
    model declares, door and columns included."""

    query = text("SELECT pg_get_functiondef('audit_event_refuse_change'::regproc)")
    with engine.connect() as connection:
        declared = connection.execute(query).scalar()
    with migrated_copy() as url:
        migrated_engine = create_engine(url)
        try:
            with migrated_engine.connect() as connection:
                migrated = connection.execute(query).scalar()
        finally:
            migrated_engine.dispose()
    assert "nexotec.door_audit_redaction" in declared
    assert migrated == declared
