"""KAN-1841 (Anto, 28.12.2026, KAN-1828 question 2, answer b): `POST /v1/sales/documents/{id}/send` asks the
right to write the document's deal beside the send dialog's own. Aftersales, inventory, parts and finance hold
the dialog's row and no Sales one: they read a contract and send none."""

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.core import permissions
from app.core.auth import AccessRole, create_access_token
from app.core.permissions import ReadModule, ReadSetting
from app.integration.models.mail import MessageDelivery
from app.platform.documents.models.document_link import DocumentLink
from app.sales.models.contract import ContractStatus, SalesContract
from app.sales.models.document import DocumentOwnerType
from app.sales.services.document import generate_contract_document
from tests.cross_context.test_kan217_send_route import _dealer, provider, scene
from tests.integration.test_kan217_messaging_providers import _connection as _messaging_connection
from tests.membership_support import bearer
from tests.token_support import dealer_group_of

__all__ = ["provider", "scene"]  # pytest fixtures, used by name

_S, _AS, _I, _P, _F = (
    AccessRole.SALES, AccessRole.AFTERSALES, AccessRole.INVENTORY, AccessRole.PARTS, AccessRole.FINANCE,
)


def _headers(dealer: uuid.UUID, user_id: uuid.UUID, *roles: AccessRole) -> dict[str, str]:
    return bearer(
        create_access_token(
            user_id=user_id, tenant_id=dealer, group_id=dealer_group_of(str(dealer)), roles=frozenset(roles),
        )
    )


def _contract_document(db, *, tenant_id: uuid.UUID, contact_id: uuid.UUID):
    contract = SalesContract(
        tenant_id=tenant_id, contract_number="C-001841", status=ContractStatus.PENDING, contact_id=contact_id,
        contact_label="Anna Muster", vehicle_source="manual", vehicle_label="VW Golf GTI",
        base_price=Decimal("38000.00"), list_price=Decimal("38000.00"), gross_price=Decimal("36000.00"),
    )
    db.add(contract)
    db.commit()
    return generate_contract_document(db, contract=contract, actor_id=None)


@pytest.fixture
def documents(db_session, scene, provider):
    """The offer's and the contract's document of one contact, the Betrieb's SMS connected."""

    dealer, author, contact_id, offer_document = scene
    _messaging_connection(db_session, "twilio", tenant_id=dealer)
    contract_document = _contract_document(db_session, tenant_id=dealer, contact_id=contact_id)
    return dealer, author, {
        DocumentOwnerType.OFFER: offer_document.id, DocumentOwnerType.CONTRACT: contract_document.id,
    }


def _post(client, document_id: uuid.UUID, headers: dict[str, str]):
    return client.post(f"/v1/sales/documents/{document_id}/send", json={"channel": "sms"}, headers=headers)


def _left_behind(db, provider) -> tuple[int, int, int]:
    db.expire_all()
    rows = [db.scalar(select(func.count()).select_from(model)) or 0 for model in (MessageDelivery, DocumentLink)]
    return rows[0], rows[1], len(provider["twilio"].requests)


@pytest.mark.parametrize("owner_type", list(DocumentOwnerType))
@pytest.mark.parametrize("role", [_AS, _I, _P, _F])
def test_a_role_that_only_reads_the_deal_sends_nothing(client, db_session, provider, documents, role, owner_type):
    dealer, author, document_ids = documents
    headers = _headers(dealer, author.id, role)

    # It opens the document, and the matrix gives it the dialog's own row.
    assert client.get(f"/v1/sales/documents/{document_ids[owner_type]}/pdf", headers=headers).status_code == 200
    assert role in permissions.CAPABILITY_MATRIX["contact_send_dialog"].write_roles

    refused = _post(client, document_ids[owner_type], headers)

    assert refused.status_code == 403, refused.text
    assert _left_behind(db_session, provider) == (0, 0, 0)


@pytest.mark.parametrize("owner_type", list(DocumentOwnerType))
def test_a_seller_without_the_manager_flag_sends_both(client, db_session, provider, documents, owner_type):
    dealer, author, document_ids = documents

    sent = _post(client, document_ids[owner_type], _headers(dealer, author.id, _S))

    assert sent.status_code == 201, sent.text
    assert _left_behind(db_session, provider) == (1, 1, 1)


def test_each_document_asks_the_row_of_its_own_deal(client, monkeypatch, documents):
    """The two rows name the same roles today; the day they differ, the right one is asked."""

    dealer, author, document_ids = documents
    closed = permissions.Capability(read_roles=permissions._NOT_TECHNICIAN, write_roles=frozenset())
    monkeypatch.setitem(permissions.CAPABILITY_MATRIX, "sales_contracts", closed)
    seller = _headers(dealer, author.id, _S)

    assert _post(client, document_ids[DocumentOwnerType.CONTRACT], seller).status_code == 403
    assert _post(client, document_ids[DocumentOwnerType.OFFER], seller).status_code == 201


def test_who_reads_sales_only_without_prices_sends_none(client, monkeypatch, documents):
    """KAN-872: a seller whose own cell is closed and who reads Sales «ohne Preise» through a second role
    writes nothing there, so sends nothing either."""

    dealer, author, document_ids = documents
    settings = {
        (_S, ReadModule.SALES): ReadSetting(may_read=False, with_prices=False),
        (_P, ReadModule.SALES): ReadSetting(may_read=True, with_prices=False),
    }
    monkeypatch.setattr(permissions, "read_settings_of", lambda _db, _principal: settings)

    refused = _post(client, document_ids[DocumentOwnerType.CONTRACT], _headers(dealer, author.id, _S, _P))

    assert refused.status_code == 403, refused.text


@pytest.mark.parametrize("role", [_S, _P])
def test_another_betriebs_document_is_a_404_whatever_the_role(client, documents, role):
    _dealer_id, _author, document_ids = documents
    other = _dealer(client)

    for document_id in document_ids.values():
        assert _post(client, document_id, _headers(other, uuid.uuid4(), role)).status_code == 404
