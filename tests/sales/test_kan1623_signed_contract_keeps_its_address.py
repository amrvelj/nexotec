"""KAN-1623: a signed Kaufvertrag printed again names the buyer at the address it was signed with,
not where he lives today. Signing freezes the lines under his name in the confirmed version (as
it freezes the legal texts, KAN-1329); a pending contract and an offer keep reading the current
domicile; a contract signed before the confirmed version held an address keeps today's behaviour,
the current one."""

from sqlalchemy import select

from app.contact.models.contact import ContactAddress
from app.sales.models.contract import ContractStatus, SalesContract
from app.sales.models.version import SalesContractVersion, VersionKind
from app.sales.services import contract as contract_service
from app.sales.services.contract import create_contract
from app.sales.services.document import generate_contract_document
from tests.sales.test_kan955_contract_document_written import ACTOR, _confirm, _documents, _offer
from tests.sales.test_sales_idempotency import (  # noqa: F401 - the fixture is used by name
    app_sessions_on_the_test_engine,
)
from tests.sales.test_sales_lifecycle_reservation import _dealership


def _signed(db_session, engine) -> tuple[SalesContract, object]:
    dealership = _dealership(db_session)
    group_id = dealership.dealer_group_id
    contract = create_contract(
        db_session, tenant_id=dealership.id, offer=_offer(db_session, dealership.id, group_id), actor_id=ACTOR
    )
    contract = _confirm(db_session, engine, db_session.get(SalesContract, contract.id), group_id)
    assert contract.status == ContractStatus.CONFIRMED
    return contract, group_id


def _move(db_session, contract) -> None:
    address = db_session.scalars(select(ContactAddress).where(ContactAddress.contact_id == contract.contact_id)).one()
    address.address_street = "Seestrasse"
    address.address_postal_code = "8002"
    db_session.commit()


def _street_lines(db_session, contract) -> list[str]:
    return [row.content_definition["addressee"]["lines"][1] for row in _documents(db_session, contract)]


def test_a_signed_contract_printed_after_a_move_names_the_signed_address(db_session, engine):
    contract, _ = _signed(db_session, engine)
    signed = db_session.scalar(
        select(SalesContractVersion.buyer_address).where(
            SalesContractVersion.contract_id == contract.id, SalesContractVersion.kind == VersionKind.CONFIRMED
        )
    )
    assert signed is not None and signed[0] == "Bahnhofstrasse 1"

    _move(db_session, contract)
    reprint = generate_contract_document(db_session, contract=db_session.get(SalesContract, contract.id), actor_id=ACTOR)

    assert reprint.content_definition["addressee"]["lines"][1:] == signed
    assert "Seestrasse 1" not in str(reprint.content_definition)
    assert set(_street_lines(db_session, contract)) == {"Bahnhofstrasse 1"}


def test_a_contract_signed_before_the_address_was_frozen_prints_the_current_one(db_session, engine, monkeypatch):
    """Today's behaviour for a contract whose confirmed version holds no address (the ticket says so)."""

    real = contract_service.record_contract_version

    def as_before(db, **kwargs):
        kwargs.pop("buyer_address", None)
        return real(db, **kwargs)

    monkeypatch.setattr(contract_service, "record_contract_version", as_before)
    contract, _ = _signed(db_session, engine)
    monkeypatch.undo()

    _move(db_session, contract)
    reprint = generate_contract_document(db_session, contract=db_session.get(SalesContract, contract.id), actor_id=ACTOR)

    assert reprint.content_definition["addressee"]["lines"][1] == "Seestrasse 1"
