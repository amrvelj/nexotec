"""KAN-962 D4 (Anto, 2026-12-10): Nexotec's own test Betrieb on staging accepts the legal texts by
a system entry - KAN-345's system path into `accept_legal_document` (`actor_id=None` and a
`system_reason`): no person is named, the audit entry has no actor and says why. Refused in
production; otherwise the same rules as a manager's acceptance. The seed's side is in
tests/test_seed_test_betrieb.py."""

import datetime as dt
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.audit_model import AuditEvent
from app.core.deployment_environment import DeploymentEnvironment
from app.core.errors import ConflictError, UnprocessableEntityError
from app.core.i18n import SwissLanguage
from app.platform.identity.models.legal import LegalAcceptance, LegalDocumentType
from app.platform.identity.services import legal_documents
from app.platform.organisation.models.dealership import Dealership
from tests import setup_checklist_support as s

REASON = "nexotec_test_betrieb_seed"


def _by_system(db_session, dealership, document, reason: str = REASON):
    return legal_documents.accept_legal_document(
        db_session,
        dealership=dealership,
        document=document,
        actor_id=None,
        ip_address=None,
        user_agent=None,
        system_reason=reason,
    )


def _betrieb(client, db_session) -> Dealership:
    dealership = db_session.get(Dealership, s.pending_dealership(client, db_session))
    assert dealership is not None
    return dealership


def test_the_system_accepts_without_naming_a_person_and_the_audit_entry_has_no_actor(client, db_session):
    dealership = _betrieb(client, db_session)
    documents = s.publish_both(db_session, "1.0", effective_date=dt.date(2026, 1, 1))

    for document in documents.values():
        _by_system(db_session, dealership, document)
    db_session.commit()

    rows = db_session.scalars(select(LegalAcceptance).where(LegalAcceptance.dealership_id == dealership.id)).all()
    assert {(row.document_type, row.version) for row in rows} == {
        (LegalDocumentType.TOS, "1.0"),
        (LegalDocumentType.DPA, "1.0"),
    }
    assert all(
        (row.user_id, row.system_reason, row.ip_address, row.user_agent) == (None, REASON, None, None) for row in rows
    )
    audits = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_type == "legal_acceptance", AuditEvent.tenant_id == dealership.id)
    ).all()
    assert len(audits) == 2
    assert all(event.actor_id is None and event.reason == REASON for event in audits)
    assert not legal_documents.acceptance_state(db_session, dealership).is_due


def test_accepting_again_records_nothing_new(client, db_session):
    dealership = _betrieb(client, db_session)
    document = s.publish_document(db_session, LegalDocumentType.TOS, "1.0", effective_date=dt.date(2026, 1, 1))

    first = _by_system(db_session, dealership, document)
    db_session.commit()
    again = _by_system(db_session, dealership, document)

    assert again.id == first.id
    assert db_session.query(LegalAcceptance).count() == 1


def test_only_the_current_version_is_accepted_by_the_system_too(client, db_session):
    dealership = _betrieb(client, db_session)
    old = s.publish_document(db_session, LegalDocumentType.TOS, "1.0", effective_date=dt.date(2026, 1, 1))
    s.publish_document(db_session, LegalDocumentType.TOS, "1.1", effective_date=dt.date(2026, 2, 1))

    with pytest.raises(ConflictError) as refused:
        _by_system(db_session, dealership, old)
    assert refused.value.details["reason"] == "legal_document_not_current"


def test_production_refuses_a_system_acceptance_whatever_the_betrieb(client, db_session, monkeypatch):
    dealership = _betrieb(client, db_session)
    document = s.publish_document(db_session, LegalDocumentType.DPA, "1.0", effective_date=dt.date(2026, 1, 1))
    monkeypatch.setattr(legal_documents, "current_deployment_environment", lambda: DeploymentEnvironment.PRODUCTION)

    with pytest.raises(ConflictError) as refused:
        _by_system(db_session, dealership, document)

    assert refused.value.details["reason"] == "legal_system_acceptance_refused"
    assert db_session.query(LegalAcceptance).count() == 0


@pytest.mark.parametrize("reason", ["", "   "])
def test_a_write_without_an_actor_must_say_why(client, db_session, reason):
    """KAN-345's helper: no actor and no reason is a programming error, never a silent system write."""
    dealership = _betrieb(client, db_session)
    document = s.publish_document(db_session, LegalDocumentType.DPA, "1.0", effective_date=dt.date(2026, 1, 1))

    with pytest.raises(ValueError):
        _by_system(db_session, dealership, document, reason)
    assert db_session.query(LegalAcceptance).count() == 0


def test_an_actor_with_a_system_reason_is_refused(client, db_session):
    dealership = _betrieb(client, db_session)
    boss = s.manager(client, db_session, dealership.id)
    document = s.publish_document(db_session, LegalDocumentType.DPA, "1.0", effective_date=dt.date(2026, 1, 1))

    with pytest.raises(ValueError):
        legal_documents.accept_legal_document(
            db_session,
            dealership=dealership,
            document=document,
            actor_id=uuid.UUID(boss["id"]),
            ip_address=None,
            user_agent=None,
            system_reason=REASON,
        )


def test_the_reason_fits_its_column(client, db_session):
    dealership = _betrieb(client, db_session)
    document = s.publish_document(db_session, LegalDocumentType.DPA, "1.0", effective_date=dt.date(2026, 1, 1))

    with pytest.raises(UnprocessableEntityError):
        _by_system(db_session, dealership, document, "x" * 65)


@pytest.mark.parametrize("named", ["neither", "both"])
def test_the_database_holds_a_person_or_a_reason_never_neither_nor_both(client, db_session, named):
    dealership = _betrieb(client, db_session)
    document = s.publish_document(db_session, LegalDocumentType.TOS, "1.0", effective_date=dt.date(2026, 1, 1))
    db_session.add(
        LegalAcceptance(
            dealership_id=dealership.id,
            legal_document_id=document.id,
            document_type=document.document_type,
            version=document.version,
            language=SwissLanguage.DE,
            user_id=uuid.uuid4() if named == "both" else None,
            system_reason=REASON if named == "both" else None,
        )
    )
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_the_list_says_the_system_accepted(client, db_session):
    dealership = _betrieb(client, db_session)
    boss = s.manager(client, db_session, dealership.id)
    tos = s.publish_document(db_session, LegalDocumentType.TOS, "1.0", effective_date=dt.date(2026, 1, 1))
    dpa = s.publish_document(db_session, LegalDocumentType.DPA, "1.0", effective_date=dt.date(2026, 1, 1))
    _by_system(db_session, dealership, tos)
    db_session.commit()
    headers = s.headers_for(boss, dealership.id)
    accepted = client.post(
        f"/v1/dealerships/{dealership.id}/legal-acceptances", json={"legalDocumentId": str(dpa.id)}, headers=headers
    )
    assert accepted.status_code == 201, accepted.text
    assert (accepted.json()["userId"], accepted.json()["systemReason"]) == (boss["id"], None)

    listed = client.get(f"/v1/dealerships/{dealership.id}/legal-acceptances", headers=headers)

    by_type = {item["documentType"]: item for item in listed.json()["items"]}
    assert (by_type["tos"]["userId"], by_type["tos"]["systemReason"]) == (None, REASON)
    assert (by_type["dpa"]["userId"], by_type["dpa"]["systemReason"]) == (boss["id"], None)
