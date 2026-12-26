"""KAN-1624: a cancel reason carries its column's length.

`sales_offer.cancelled_reason` and `sales_contract.cancelled_reason` hold 500
characters. One character more is the caller's mistake (422), not a database
failure; the longest allowed text is saved. (The photo URL: tests/inventory/
test_kan1624_media_url_length.py.)
"""

import uuid

from app.core.auth import AccessRole, create_access_token
from tests.identity_support import create_dealership, create_user
from tests.sales.test_kan928_contract_reopen import _contract_from
from tests.sales.test_sales_owner import _as
from tests.sales.test_sales_seller_only_write import _open_unassigned_offer
from tests.token_support import dealer_group_of


def _sales_headers() -> dict[str, str]:
    tenant_id = uuid.uuid4()
    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=tenant_id, group_id=dealer_group_of(tenant_id),
        roles=frozenset({AccessRole.SALES}),
    )
    return {"Authorization": f"Bearer {token}"}


def _cancel_offer(client, reason: str):
    headers = _sales_headers()
    offer = client.post("/v1/sales/offers", headers=headers).json()
    return client.post(
        f"/v1/sales/offers/{offer['id']}/cancel",
        json={"reason": reason},
        headers={**headers, "If-Match": str(offer["version"])},
    )


def test_an_offer_cancel_reason_one_character_too_long_is_422(client):
    response = _cancel_offer(client, "x" * 501)
    assert response.status_code == 422, response.text


def test_an_offer_cancel_reason_of_500_characters_is_saved(client):
    response = _cancel_offer(client, "x" * 500)
    assert response.status_code == 200, response.text
    assert response.json()["cancelledReason"] == "x" * 500


def _cancel_contract(client, db_session, reason: str):
    seller = create_user(client, create_dealership(client))
    contract = _contract_from(client, seller, _open_unassigned_offer(client, db_session, seller))
    return client.post(
        f"/v1/sales/contracts/{contract['id']}/cancel",
        json={"reason": reason},
        headers={**_as(seller), "If-Match": str(contract["version"])},
    )


def test_a_contract_cancel_reason_one_character_too_long_is_422(client, db_session):
    response = _cancel_contract(client, db_session, "x" * 501)
    assert response.status_code == 422, response.text


def test_a_contract_cancel_reason_of_500_characters_is_saved(client, db_session):
    response = _cancel_contract(client, db_session, "x" * 500)
    assert response.status_code == 200, response.text
    assert response.json()["cancelledReason"] == "x" * 500
