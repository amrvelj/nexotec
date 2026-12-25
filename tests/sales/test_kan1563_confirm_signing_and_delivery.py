"""KAN-1563 (Anto, 24.12.2026, A) — «Vertrag bestätigen» signs on today's date and may name the
agreed delivery day.

The confirm body takes an optional `deliveryDate`; it fills the contract's handover row
(«Übergabe», KAN-1375, ADR-408 (1)) in the signing's own transaction, audited as
`handover_scheduled`, and the deal row carries it at once. A confirmation without a body is
unchanged. `signedAt` is the server's stamp; no body field sets it. The Kaufvertrag prints the
agreed day when one is set, and a blank «Ort, Datum» line above each signature. Postgres lane.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.audit_model import AuditEvent
from app.core.i18n import SwissLanguage
from app.platform.documents.schemas.document_content import KeyValueBlock, SignatureBlock
from app.sales.models.contract import ContractStatus, SalesContract
from app.sales.models.contract_handover import SalesContractHandover
from app.sales.models.deal import SalesDeal
from app.sales.services.document import build_contract_content
from tests.sales.test_kan1375_contract_handover import _headers
from tests.sales.test_sales_documents import _bare_contract
from tests.sales.test_sales_idempotency import (  # noqa: F401 - the fixture is used by name
    _confirmable_contract,
    _dealership,
    _with_address,
    app_sessions_on_the_test_engine,
)


def _pending(db_session):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    contract = _with_address(db_session, _confirmable_contract(db_session, dealership.id, group_id), group_id)
    return contract, _headers(dealership.id, group_id)


def _confirm(client, contract, headers, body=None):
    return client.post(
        f"/v1/sales/contracts/{contract.id}/confirm",
        headers={**headers, "If-Match": str(contract.version)},
        json=body,
    )


@pytest.mark.usefixtures("app_sessions_on_the_test_engine")
def test_confirming_with_a_delivery_day_fills_the_handover_in_the_same_step(client, db_session):
    contract, headers = _pending(db_session)

    response = _confirm(client, contract, headers, {"deliveryDate": "2027-02-01"})

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "confirmed"
    assert response.json()["signedAt"] is not None
    handover = client.get(f"/v1/sales/contracts/{contract.id}/handover", headers=headers).json()
    assert (handover["deliveryDate"], handover["deliveryTime"], handover["deliveryTentative"], handover["version"]) == (
        "2027-02-01", None, False, 1,
    )
    db_session.expire_all()
    deal = db_session.scalars(select(SalesDeal).where(SalesDeal.contract_id == contract.id)).one()
    assert deal.delivery_date == dt.date(2027, 2, 1)
    audit = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_id == contract.id, AuditEvent.action == "handover_scheduled")
    ).one()
    assert audit.after == {"deliveryDate": "2027-02-01", "deliveryTime": None, "deliveryTentative": False}


@pytest.mark.usefixtures("app_sessions_on_the_test_engine")
def test_confirming_without_a_body_leaves_no_handover(client, db_session):
    contract, headers = _pending(db_session)

    # The old call shape, no body at all, still confirms.
    assert _confirm(client, contract, headers).status_code == 200

    assert db_session.scalars(
        select(SalesContractHandover).where(SalesContractHandover.contract_id == contract.id)
    ).first() is None


@pytest.mark.usefixtures("app_sessions_on_the_test_engine")
def test_the_signing_date_is_the_servers_and_cannot_be_sent(client, db_session):
    contract, headers = _pending(db_session)

    before = dt.datetime.now(dt.UTC)
    # An unknown field is ignored (CamelModel), so a sent signing date changes nothing.
    response = _confirm(client, contract, headers, {"signedAt": "2020-01-01T00:00:00Z"})

    assert response.status_code == 200, response.text
    db_session.expire_all()
    signed_at = db_session.get(SalesContract, contract.id).signed_at
    assert signed_at is not None and before <= signed_at <= dt.datetime.now(dt.UTC)


@pytest.mark.usefixtures("app_sessions_on_the_test_engine")
def test_a_refused_confirmation_writes_no_handover(client, db_session):
    contract, headers = _pending(db_session)
    contract.status = ContractStatus.CANCELLED
    db_session.commit()

    response = _confirm(client, contract, headers, {"deliveryDate": "2027-02-01"})

    assert response.status_code == 409
    assert db_session.scalars(
        select(SalesContractHandover).where(SalesContractHandover.contract_id == contract.id)
    ).first() is None


@pytest.mark.usefixtures("app_sessions_on_the_test_engine")
def test_a_confirmation_failing_after_the_handover_write_keeps_neither(client, db_session, monkeypatch):
    """The handover row is written inside the signing's transaction: a failure after it (here the
    deal row) rolls both back and runs the existing compensation; the contract stays pending."""

    from app.sales.services import contract as contract_service

    contract, headers = _pending(db_session)

    def _fail(*_args, **_kwargs):
        raise RuntimeError("deal row failed")

    monkeypatch.setattr(contract_service, "upsert_deal_projection", _fail)
    with pytest.raises(RuntimeError):
        _confirm(client, contract, headers, {"deliveryDate": "2027-02-01"})

    db_session.expire_all()
    assert db_session.get(SalesContract, contract.id).status == ContractStatus.PENDING
    assert db_session.scalars(
        select(SalesContractHandover).where(SalesContractHandover.contract_id == contract.id)
    ).first() is None


def _handover(day: dt.date, time: dt.time | None = None, tentative: bool = False) -> SalesContractHandover:
    return SalesContractHandover(
        tenant_id=uuid.uuid4(), contract_id=uuid.uuid4(), delivery_date=day, delivery_time=time,
        delivery_tentative=tentative, version=1,
    )


def _rows(content) -> dict[str, str]:
    return {row.label: row.value for block in content.blocks if isinstance(block, KeyValueBlock) for row in block.rows}


def test_the_kaufvertrag_prints_the_agreed_delivery_day_in_four_languages():
    contract = _bare_contract()
    handover = _handover(dt.date(2027, 2, 1), dt.time(10, 30), tentative=True)
    expected = {
        SwissLanguage.DE: ("Übergabe am", "01.02.2027, 10:30 Uhr (voraussichtlich)"),
        SwissLanguage.FR: ("Remise le", "01.02.2027, 10:30 (provisoire)"),
        SwissLanguage.IT: ("Consegna il", "01.02.2027, ore 10:30 (provvisoria)"),
        SwissLanguage.EN: ("Handover on", "01.02.2027, 10:30 (provisional)"),
    }
    for language, (label, value) in expected.items():
        content = build_contract_content(contract, language=language, vat_rate=Decimal("8.10"), handover=handover)
        assert _rows(content)[label] == value


def test_the_kaufvertrag_without_an_agreed_day_prints_no_handover_line():
    content = build_contract_content(_bare_contract(), language=SwissLanguage.DE, vat_rate=Decimal("8.10"))

    assert "Übergabe am" not in _rows(content)
    plain = build_contract_content(
        _bare_contract(), language=SwissLanguage.DE, vat_rate=Decimal("8.10"),
        handover=_handover(dt.date(2027, 2, 1)),
    )
    assert _rows(plain)["Übergabe am"] == "01.02.2027"


def test_each_signature_has_a_blank_place_and_date_line_above_it():
    content = build_contract_content(_bare_contract(), language=SwissLanguage.FR, vat_rate=None)

    signatures = [block for block in content.blocks if isinstance(block, SignatureBlock)]
    assert [block.labels for block in signatures] == [["Lieu, date", "Lieu, date"], ["Acheteur", "Vendeur"]]
    assert signatures[0].signer_user_ids == []
