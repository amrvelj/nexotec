"""KAN-927 (FR-I-10, FR-S-14) — the stock car's «Offerten & Verträge» tab
reads the Betrieb's offers and contracts on that one car:
`GET /v1/sales/offers?stockItemId=…` and `GET /v1/sales/contracts?stockItemId=…`.
Before, both lists filtered by contact only, so the tab could not exist.
On Postgres.
"""

import uuid

from app.core.auth import AccessRole, create_access_token
from app.sales.services.contract import create_contract
from tests.sales.offer_support import as_sent
from tests.sales.test_sales_offer_refinements import _make_dealership, _offer_with_vehicle, _stock_item
from tests.token_support import dealer_group_of


def _headers(tenant_id: uuid.UUID) -> dict[str, str]:
    token = create_access_token(
        user_id=uuid.uuid4(),
        tenant_id=tenant_id,
        group_id=dealer_group_of(str(tenant_id)),
        roles=frozenset({AccessRole.SALES}),
    )
    return {"Authorization": f"Bearer {token}"}


def _ids(response) -> set[str]:
    assert response.status_code == 200, response.text
    return {row["id"] for row in response.json()["items"]}


def test_offers_and_contracts_narrow_to_one_stock_car(client, db_session):
    dealership = _make_dealership(db_session)
    car, other_car = _stock_item(db_session, dealership.id), _stock_item(db_session, dealership.id)
    offer = as_sent(db_session, _offer_with_vehicle(db_session, dealership.id, car))
    contracted_offer = as_sent(db_session, _offer_with_vehicle(db_session, dealership.id, car))
    contract = create_contract(db_session, tenant_id=dealership.id, offer=contracted_offer, actor_id=uuid.uuid4())
    other_offer = as_sent(db_session, _offer_with_vehicle(db_session, dealership.id, other_car))
    db_session.commit()
    headers = _headers(dealership.id)

    offers = _ids(client.get(f"/v1/sales/offers?stockItemId={car.id}", headers=headers))
    contracts = _ids(client.get(f"/v1/sales/contracts?stockItemId={car.id}", headers=headers))

    assert offers == {str(offer.id), str(contracted_offer.id)}
    assert contracts == {str(contract.id)}
    assert str(other_offer.id) in _ids(client.get(f"/v1/sales/offers?stockItemId={other_car.id}", headers=headers))
    # Without the filter: every offer of the Betrieb (never a draft, KAN-1695).
    assert {str(offer.id), str(contracted_offer.id), str(other_offer.id)} <= _ids(
        client.get("/v1/sales/offers", headers=headers)
    )


def test_another_betriebs_car_lists_nothing(client, db_session):
    """The lists stay scoped to the token's Betrieb (rule 7): a stock item id
    of another Betrieb finds none of its deals — and the filter applies: the
    stranger's own deal on its own car is not listed under the foreign id
    either (without the filter it would be)."""

    dealership = _make_dealership(db_session)
    car = _stock_item(db_session, dealership.id)
    as_sent(db_session, _offer_with_vehicle(db_session, dealership.id, car))
    stranger_betrieb = _make_dealership(db_session)
    own_offer = as_sent(
        db_session, _offer_with_vehicle(db_session, stranger_betrieb.id, _stock_item(db_session, stranger_betrieb.id))
    )
    db_session.commit()
    stranger = _headers(stranger_betrieb.id)

    assert str(own_offer.id) in _ids(client.get("/v1/sales/offers", headers=stranger))
    assert _ids(client.get(f"/v1/sales/offers?stockItemId={car.id}", headers=stranger)) == set()
    assert _ids(client.get(f"/v1/sales/contracts?stockItemId={car.id}", headers=stranger)) == set()
