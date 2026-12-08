"""KAN-828 PR-1 (CLAUDE.md rule 10; ADR-218): the nightly drift check of the
encrypted columns. A value the configured key no longer opens, and a
contact whose UID search key does not match its decrypted UID, are
reconciliation findings with an alarm and a gauge — never noticed only when
a user's UID search silently stops matching. Every `EncryptedString`
column of the application is checked by its owning context."""

import uuid

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import Text, select, type_coerce, update

from app.contact import reconciliation as contact_reconciliation
from app.contact.models.contact import Contact, ContactType, Language
from app.core import encrypted_drift
from app.core.blind_index import uid_search_key
from app.core.encrypted_drift import latest_encryption_drift_count
from app.core.reconciliation import ReconciliationAlarm
from app.core.reconciliation_model import ReconciliationOrphan, ReconciliationRun
from app.core.types import EncryptedString
from app.db import Base
from app.integration import reconciliation as integration_reconciliation
from app.platform import reconciliation as platform_reconciliation
from app.reconciliation_runner import _ENCRYPTION_DRIFT_JOBS, MultiContextReconciliationAlarm, run_all

UID = "CHE-116.281.710"


def _contact(db_session, number: str, tax_id: str | None = UID) -> Contact:
    contact = Contact(
        group_id=uuid.uuid4(), contact_number=number, contact_type=ContactType.BUSINESS, language=Language.DE,
        company_name="Garage AG", tax_id=tax_id,
    )
    db_session.add(contact)
    db_session.commit()
    return contact


def _store_raw(db_session, contact_id: uuid.UUID, **raw) -> None:
    """Write stored text past the type, as another key or a bad writer would."""

    values = {
        key: type_coerce(value, Text()) if key == "tax_id" else value for key, value in raw.items()
    }
    db_session.execute(update(Contact).where(Contact.id == contact_id).values(**values))
    db_session.commit()


def _findings(db_session, run_id) -> list[tuple[str, uuid.UUID]]:
    rows = db_session.execute(
        select(ReconciliationOrphan.check_label, ReconciliationOrphan.source_row_id).where(ReconciliationOrphan.run_id == run_id)
    ).all()
    return sorted((label, row_id) for label, row_id in rows)


def test_clean_values_are_a_clean_run(db_session):
    _contact(db_session, "K-1")
    _contact(db_session, "K-2", tax_id=None)
    _contact(db_session, "K-3", tax_id="kein UID")  # no UID: no search key, and none expected

    run = contact_reconciliation.run_encryption_drift(db_session)

    assert run.context == "contact.encryption"
    assert run.orphans_found == 0
    assert run.checks_run == 2  # the value decrypts; its search key matches


def test_a_value_another_key_wrote_is_a_finding_with_an_alarm(db_session):
    good = _contact(db_session, "K-1")
    bad = _contact(db_session, "K-2")
    _store_raw(db_session, bad.id, tax_id=Fernet(Fernet.generate_key()).encrypt(UID.encode()).decode())

    with pytest.raises(ReconciliationAlarm) as raised:
        contact_reconciliation.run_encryption_drift(db_session)

    assert _findings(db_session, raised.value.run.id) == [("contact.tax_id does not decrypt", bad.id)]
    assert good.id not in {orphan.source_row_id for orphan in raised.value.orphans}


def test_text_that_is_no_ciphertext_at_all_is_a_finding(db_session):
    bad = _contact(db_session, "K-1")
    _store_raw(db_session, bad.id, tax_id="CHE-116.281.710")  # a plaintext UID written past the type

    with pytest.raises(ReconciliationAlarm) as raised:
        contact_reconciliation.run_encryption_drift(db_session)

    assert _findings(db_session, raised.value.run.id) == [("contact.tax_id does not decrypt", bad.id)]


def test_a_search_key_that_does_not_match_its_uid_is_a_finding(db_session):
    stale = _contact(db_session, "K-1")
    missing = _contact(db_session, "K-2")
    _contact(db_session, "K-3")
    _store_raw(db_session, stale.id, tax_id_search_key=uid_search_key("CHE-109.322.551"))
    _store_raw(db_session, missing.id, tax_id_search_key=None)

    with pytest.raises(ReconciliationAlarm) as raised:
        contact_reconciliation.run_encryption_drift(db_session)

    assert _findings(db_session, raised.value.run.id) == sorted([
        ("contact.tax_id_search_key does not match tax_id", stale.id),
        ("contact.tax_id_search_key does not match tax_id", missing.id),
    ])


def test_it_samples_both_ends_of_the_table(db_session, monkeypatch):
    """The oldest and newest rows by their UUIDv7 id: a key change breaks
    every row, so either end shows it; a half-run rotation leaves the
    oldest behind."""

    monkeypatch.setattr(encrypted_drift, "SAMPLE_PER_END", 1)
    contacts = [_contact(db_session, f"K-{i}") for i in range(3)]
    other_key = Fernet(Fernet.generate_key())
    for contact in contacts:
        _store_raw(db_session, contact.id, tax_id=other_key.encrypt(UID.encode()).decode())

    with pytest.raises(ReconciliationAlarm) as raised:
        contact_reconciliation.run_encryption_drift(db_session)

    found = {row_id for _label, row_id in _findings(db_session, raised.value.run.id)}
    assert found == {contacts[0].id, contacts[-1].id}


def test_the_check_only_reads(db_session):
    bad = _contact(db_session, "K-1")
    ciphertext = Fernet(Fernet.generate_key()).encrypt(UID.encode()).decode()
    _store_raw(db_session, bad.id, tax_id=ciphertext, tax_id_search_key="x")

    with pytest.raises(ReconciliationAlarm):
        contact_reconciliation.run_encryption_drift(db_session)

    stored = db_session.execute(
        select(type_coerce(Contact.tax_id, Text()), Contact.tax_id_search_key, Contact.version).where(Contact.id == bad.id)
    ).one()
    assert stored == (ciphertext, "x", 1)


def test_the_gauge_reads_the_latest_runs_and_is_unset_before_any(db_session):
    assert latest_encryption_drift_count(db_session) is None

    bad = _contact(db_session, "K-1")
    _store_raw(db_session, bad.id, tax_id="not a token")
    with pytest.raises(ReconciliationAlarm):
        contact_reconciliation.run_encryption_drift(db_session)
    platform_reconciliation.run_encryption_drift(db_session)
    assert latest_encryption_drift_count(db_session) == 1

    _store_raw(db_session, bad.id, tax_id=Fernet(Fernet.generate_key()).encrypt(b"x").decode())
    other = _contact(db_session, "K-2")
    _store_raw(db_session, other.id, tax_id="nor this")
    with pytest.raises(ReconciliationAlarm):
        contact_reconciliation.run_encryption_drift(db_session)
    assert latest_encryption_drift_count(db_session) == 2, "the latest run of each context, not every run"


def test_run_all_runs_the_drift_checks_and_alarms_with_them(db_session):
    bad = _contact(db_session, "K-1")
    _store_raw(db_session, bad.id, tax_id="not a token")

    with pytest.raises(MultiContextReconciliationAlarm) as raised:
        run_all(db_session)

    assert "contact.encryption" in {alarm.run.context for alarm in raised.value.alarms}
    contexts = set(db_session.scalars(select(ReconciliationRun.context)).all())
    assert {"platform.encryption", "contact.encryption", "integration.encryption"} <= contexts


def test_every_encrypted_column_is_checked_by_its_context():
    """A new `EncryptedString` column fails here until its owning context's
    `ENCRYPTED_COLUMNS` names it."""

    encrypted = {
        (table.name, column.name)
        for table in Base.metadata.tables.values()
        for column in table.columns
        if isinstance(column.type, EncryptedString)
    }
    checked = {
        (column.table, column.value.key)
        for module in (contact_reconciliation, platform_reconciliation, integration_reconciliation)
        for column in module.ENCRYPTED_COLUMNS
    }
    assert encrypted, "found no encrypted column — the guard is looking at nothing"
    assert checked == encrypted
    assert len(_ENCRYPTION_DRIFT_JOBS) == 3
    assert all(column.value.class_.__tablename__ == column.table for module in (
        contact_reconciliation, platform_reconciliation, integration_reconciliation) for column in module.ENCRYPTED_COLUMNS)


def test_the_heartbeat_helper_sets_the_drift_gauge_beside_the_age(db_session, monkeypatch):
    """`app/worker.py`'s heartbeat calls `record_reconciliation_gauges`: the
    reconciliation's age and the drift count, from the latest runs."""

    from app.core import reconciliation_gauges

    recorded: dict[str, object] = {}
    monkeypatch.setattr(reconciliation_gauges, "record_reconciliation_age_seconds", lambda s: recorded.__setitem__("age", s))
    monkeypatch.setattr(reconciliation_gauges, "record_encryption_drift_count", lambda n: recorded.__setitem__("drift", n))

    assert reconciliation_gauges.record_reconciliation_gauges(db_session) is None
    assert recorded == {"age": None, "drift": None}, "no run yet: both gauges unset, never a reassuring 0"

    bad = _contact(db_session, "K-1")
    _store_raw(db_session, bad.id, tax_id="not a token")
    with pytest.raises(ReconciliationAlarm):
        contact_reconciliation.run_encryption_drift(db_session)

    age = reconciliation_gauges.record_reconciliation_gauges(db_session)
    assert age is not None and recorded["age"] == age
    assert recorded["drift"] == 1
