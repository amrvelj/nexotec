"""KAN-1176 — a contract whose invoice is requested says who asked, beside the day.

«Rechnung anfordern» stamps `invoice_requested_by` (the user) and
`invoice_requested_by_label` (the name as it stood) with `invoice_requested_at`;
the contract read returns both, after a reload too, so the header can show
them. The name is a record of its moment: a later rename does not change it.
The id is reconciled nightly (an id naming no user is an orphan). Postgres
lane (ADR-011).
"""

import uuid

from sqlalchemy import update

from app.core.auth import AccessRole, create_access_token
from app.core.reconciliation import find_orphans
from app.platform.identity.models.user import User
from app.sales import reconciliation
from app.sales.models.contract import SalesContract
from tests.identapi_support import make_user
from tests.sales.test_sales_idempotency import _dealership, _invoiceable_contract

_CHECK = "sales_contract.invoice_requested_by -> user.id"


def _headers(tenant_id: uuid.UUID, group_id: uuid.UUID, user_id: uuid.UUID) -> dict[str, str]:
    token = create_access_token(
        user_id=user_id, tenant_id=tenant_id, group_id=group_id, roles=frozenset({AccessRole.SALES})
    )
    return {"Authorization": f"Bearer {token}"}


def _request(client, contract: SalesContract, headers: dict[str, str]) -> dict:
    response = client.post(
        f"/v1/sales/contracts/{contract.id}/request-invoice", headers={**headers, "If-Match": str(contract.version)}
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_the_contract_says_who_requested_the_invoice_after_a_reload_too(client, db_session, engine):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    seller = make_user(db_session, tenant_id=dealership.id, first_name="Maria", last_name="Verkauf")
    contract = _invoiceable_contract(db_session, engine, dealership.id, group_id)
    headers = _headers(dealership.id, group_id, seller.id)

    before = client.get(f"/v1/sales/contracts/{contract.id}", headers=headers).json()
    assert before["invoiceRequestedBy"] is None and before["invoiceRequestedByLabel"] is None

    requested = _request(client, contract, headers)
    assert requested["invoiceRequestedBy"] == str(seller.id)
    assert requested["invoiceRequestedByLabel"] == "Maria Verkauf"

    reloaded = client.get(f"/v1/sales/contracts/{contract.id}", headers=headers).json()
    assert reloaded["invoiceRequestedAt"] == requested["invoiceRequestedAt"]
    assert reloaded["invoiceRequestedBy"] == str(seller.id)
    assert reloaded["invoiceRequestedByLabel"] == "Maria Verkauf"


def test_the_name_is_the_one_that_stood_at_the_request(client, db_session, engine):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    seller = make_user(db_session, tenant_id=dealership.id, first_name="Maria", last_name="Verkauf")
    contract = _invoiceable_contract(db_session, engine, dealership.id, group_id)
    headers = _headers(dealership.id, group_id, seller.id)
    _request(client, contract, headers)

    db_session.execute(update(User).where(User.id == seller.id).values(last_name="Neuname"))
    db_session.commit()

    reloaded = client.get(f"/v1/sales/contracts/{contract.id}", headers=headers).json()
    assert reloaded["invoiceRequestedByLabel"] == "Maria Verkauf"


def test_a_requester_naming_no_user_keeps_the_id_without_a_name_and_is_reported(client, db_session, engine):
    """A token whose user has no row (as a minted test token): the request is recorded, the
    name stays empty, and the nightly reconciliation reports the id as an orphan."""

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    nobody = uuid.uuid4()
    contract = _invoiceable_contract(db_session, engine, dealership.id, group_id)

    requested = _request(client, contract, _headers(dealership.id, group_id, nobody))
    assert requested["invoiceRequestedBy"] == str(nobody)
    assert requested["invoiceRequestedByLabel"] is None

    check = next(c for c in reconciliation.CHECKS if getattr(c, "label", None) == _CHECK)
    assert (contract.id, nobody) in [(row_id, fk) for row_id, fk in find_orphans(db_session, check)]


def test_a_requester_who_exists_is_no_orphan(client, db_session, engine):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    seller = make_user(db_session, tenant_id=dealership.id, first_name="Maria", last_name="Verkauf")
    contract = _invoiceable_contract(db_session, engine, dealership.id, group_id)
    _request(client, contract, _headers(dealership.id, group_id, seller.id))

    check = next(c for c in reconciliation.CHECKS if getattr(c, "label", None) == _CHECK)
    assert all(row_id != contract.id for row_id, _ in find_orphans(db_session, check))
