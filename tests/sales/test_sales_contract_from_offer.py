"""KAN-921 PR-1: «Vertrag erstellen» on an open offer, at the API.

The contract is made from the offer as committed — buyer, car, price build-up
and trade-in carried — and the offer is then read-only (KAN-408). A cancelled
offer is closed: it makes no contract (409 `offer_cancelled`).

Every value here is invented.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import func, select

from app.core.outbox_model import OutboxMessage
from app.sales.models.contract import SalesContract
from tests.identity_support import create_dealership, create_user
from tests.platform.test_user_deactivation import _as, _contact_for, _offer_for

TRADE_IN_VIN = "WVWZZZ1KZAW921001"


def _with_version(client, seller: dict, path: str) -> dict[str, str]:
    current = client.get(path, headers=_as(seller)).json()
    return {**_as(seller), "If-Match": str(current["version"])}


def _priced_offer(client, seller: dict, buyer: dict) -> dict:
    offer = _offer_for(client, seller)
    path = f"/v1/sales/offers/{offer['id']}"
    patched = client.patch(
        path,
        json={
            "contactId": buyer["id"],
            "vehicleSource": "manual",
            "vehicleLabel": "Škoda Octavia Combi",
            "manualBasePrice": "31500.00",
            "discountType": "amount",
            "discountValue": "1500.00",
        },
        headers=_with_version(client, seller, path),
    )
    assert patched.status_code == 200, patched.text
    trade_in = client.post(
        f"{path}/trade-in",
        json={"vin": TRADE_IN_VIN, "vehicleLabel": "Opel Corsa 1.2"},
        headers=_with_version(client, seller, path),
    )
    assert trade_in.status_code == 200, trade_in.text
    return trade_in.json()


def _open_offer(client, seller: dict, buyer: dict) -> dict:
    offer = _priced_offer(client, seller, buyer)
    path = f"/v1/sales/offers/{offer['id']}"
    document = client.post(f"{path}/documents", headers=_as(seller))
    assert document.status_code == 201, document.text
    finalized = client.post(f"{path}/finalize", headers=_with_version(client, seller, path))
    assert finalized.status_code == 200, finalized.text
    assert finalized.json()["status"] == "open"
    return finalized.json()


def _created_events(db_session) -> int:
    return db_session.scalar(
        select(func.count()).select_from(OutboxMessage).where(OutboxMessage.event_type == "sales.contract.created")
    )


def test_a_cancelled_offer_makes_no_contract(client, db_session):
    seller = create_user(client, create_dealership(client), firstName="Sara", lastName="Seller")
    offer = _offer_for(client, seller)
    path = f"/v1/sales/offers/{offer['id']}"
    cancelled = client.post(
        f"{path}/cancel", json={"reason": "Kunde hat abgesagt."}, headers=_with_version(client, seller, path)
    )
    assert cancelled.status_code == 200, cancelled.text

    response = client.post("/v1/sales/contracts", json={"offerId": offer["id"]}, headers=_as(seller))

    assert response.status_code == 409, response.text
    assert response.json()["error"]["details"] == {"reason": "offer_cancelled", "offerNumber": offer["offerNumber"]}
    assert db_session.scalar(select(func.count()).select_from(SalesContract)) == 0
    assert _created_events(db_session) == 0


def test_a_contract_from_an_open_offer_carries_buyer_car_price_and_trade_in_and_locks_the_offer(client, db_session):
    """Characterisation at the API of what the service tests already prove
    piece by piece: the exit criterion's «contact, car, pricing, trade-in
    carried; the offer read-only as KAN-408 rules» in one flow."""

    seller = create_user(client, create_dealership(client), firstName="Sara", lastName="Seller")
    buyer = _contact_for(client, seller, firstName="Anna", lastName="Käuferin")
    offer = _open_offer(client, seller, buyer)

    created = client.post("/v1/sales/contracts", json={"offerId": offer["id"]}, headers=_as(seller))

    assert created.status_code == 201, created.text
    contract = created.json()
    assert (contract["offerId"], contract["offerNumber"]) == (offer["id"], offer["offerNumber"])
    assert contract["status"] == "pending"
    for field in ("contactId", "contactLabel", "vehicleSource", "vehicleLabel", "vehicleCondition"):
        assert contract[field] == offer[field], field
    for field in (
        "manualBasePrice", "basePrice", "listPrice", "totalBeforeDiscount", "discountType", "discountValue",
        "discountAmount", "grossPrice", "payable",
    ):
        assert contract[field] == offer[field], field
    assert Decimal(contract["payable"]) == Decimal("30000.00")
    assert (contract["tradeInVin"], contract["tradeInLabel"]) == (TRADE_IN_VIN, "Opel Corsa 1.2")
    assert contract["tradeInVehicleId"] == offer["tradeInVehicleId"]

    event = db_session.scalars(
        select(OutboxMessage).where(OutboxMessage.event_type == "sales.contract.created")
    ).one()
    assert event.payload["offerId"] == offer["id"] and event.payload["contactId"] == buyer["id"]

    path = f"/v1/sales/offers/{offer['id']}"
    reread = client.get(path, headers=_as(seller)).json()
    assert reread["liveContractId"] == contract["id"] and reread["liveContractNumber"] == contract["contractNumber"]
    for refused in (
        client.patch(path, json={"ownerUserId": seller["id"]}, headers=_with_version(client, seller, path)),
        client.post(f"{path}/documents", headers=_as(seller)),
    ):
        assert refused.status_code == 409, refused.text
        assert refused.json()["error"]["details"]["reason"] == "offer_has_contract"

    again = client.post("/v1/sales/contracts", json={"offerId": offer["id"]}, headers=_as(seller))
    assert again.status_code == 409, again.text
    assert again.json()["error"]["details"]["reason"] == "offer_already_contracted"
    assert uuid.UUID(contract["id"])
