"""KAN-920 (Anto, 2026-12-03): the purchase dialog's checks, a stock price's
plausibility, and landed cost as Wagenbuch lines. Over HTTP, on Postgres.

- Q1: a price at or below zero is refused (422 `price_not_positive`, naming
  the field) — at purchase, on a stock item's create and PATCH, and in the
  pricing dialog. A price far from the car's list or purchase price is never
  refused: the screen asks the dealer to confirm it. A car a contract reserves
  has its price changed all the same; its read names the contract.
- A VIN neither 17 characters nor a pre-1981 chassis number its configuration
  carries is refused at purchase (422).
- Q2 (ADR-254): «Nebenkosten» at purchase book a Wagenbuch `landed_cost`
  line, which the storno reverses; the stock item's `landedCost` figure is
  gone from the API.
"""

import datetime as dt
import uuid
from decimal import Decimal

from app.core.auth import AccessRole, create_access_token
from app.inventory.models.sales_contract import ProjectedContractStatus
from app.inventory.models.stock_item import StockItem
from app.inventory.services.reservation import reserve_and_flush
from app.inventory.services.sales_contract import ContractFact, apply_contract_fact
from tests.configuration_test_support import stock_configuration_id
from tests.dealership_support import valid_uid
from tests.stock_support import supplier_over_api
from tests.token_support import dealer_group_of, give_vat_rate
from tests.vin_support import unique_vin

VIN = "WVWZZZ1KZAW004461"


def _token(client) -> str:
    payload = {
        "legalName": "Garage Musterbetrieb AG",
        "franchiseType": "independent",
        "address": {"street": "Bahnhofstrasse", "houseNumber": "1", "postalCode": "8001", "locality": "Zürich", "canton": "ZH"},
        "phone": "+41441234567",
        "uid": valid_uid(),
    }
    admin = create_access_token(
        user_id=uuid.uuid4(), tenant_id=uuid.uuid4(), group_id=uuid.uuid4(), roles=frozenset({AccessRole.PLATFORM_ADMIN})
    )
    response = client.post("/v1/dealerships", json=payload, headers={"Authorization": f"Bearer {admin}"})
    assert response.status_code == 201, response.text
    tenant_id = response.json()["id"]
    give_vat_rate(tenant_id)
    return create_access_token(
        user_id=uuid.uuid4(), tenant_id=uuid.UUID(tenant_id), group_id=dealer_group_of(tenant_id),
        roles=frozenset({AccessRole.INVENTORY}),
    )


def _auth(token: str, **extra: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", **extra}


def _create(client, db_session, token: str, **body) -> dict:
    body = {"vehicleLabel": "VW Golf", "condition": "used", "configurationId": stock_configuration_id(db_session, token), **body}
    response = client.post("/v1/inventory/stock-items", json=body, headers=_auth(token))
    assert response.status_code == 201, response.text
    return response.json()


def _purchase(client, token: str, item: dict, **body):
    headers = _auth(token, **{"If-Match": str(item["version"])})
    return client.post(
        f"/v1/inventory/stock-items/{item['id']}/purchase",
        json={
            "odometerKm": 42_000,
            "keyCount": 2,
            "supplierIsVatRegistered": False,
            "purchasePrice": "8000.00",
            "purchaseDate": "2026-10-30",
            "supplierContactId": supplier_over_api(client, headers),
            "vin": VIN,
            **body,
        },
        headers=headers,
    )


def _ledger(client, token: str, item_id: str) -> list[dict]:
    response = client.get(f"/v1/inventory/stock-items/{item_id}/ledger-entries", headers=_auth(token))
    assert response.status_code == 200, response.text
    return response.json()["items"]


def _refusal(response) -> dict:
    assert response.status_code == 422, response.text
    return response.json()["error"]["details"]


# --- Q1: only a price at or below zero is refused -------------------------


def test_a_purchase_price_at_or_below_zero_is_refused_naming_the_field(client, db_session):
    token = _token(client)
    item = _create(client, db_session, token)

    for price in ("-500.00", "0", "0.00"):
        details = _refusal(_purchase(client, token, item, purchasePrice=price))
        assert details == {"reason": "price_not_positive", "field": "purchasePrice"}

    db_session.expire_all()
    stored = db_session.get(StockItem, uuid.UUID(item["id"]))
    assert stored.purchase_price is None
    assert stored.lifecycle_status.value == "pipeline"  # refused before the VIN promoted anything
    assert _ledger(client, token, item["id"]) == []


def test_negative_nebenkosten_are_refused(client, db_session):
    token = _token(client)
    item = _create(client, db_session, token)

    details = _refusal(_purchase(client, token, item, additionalCosts="-1.00"))

    assert details == {"reason": "amount_negative", "field": "additionalCosts"}


def test_a_vin_that_is_neither_a_vin_nor_the_configurations_chassis_number_is_refused(client, db_session):
    """«ABC» in the dialog: the shape passes as a chassis number, but a car
    with one is bought only under its configuration's — refused, nothing
    written."""

    token = _token(client)
    item = _create(client, db_session, token)

    details = _refusal(_purchase(client, token, item, vin="ABC"))
    assert details["reason"] == "chassis_number_requires_configuration"
    assert details["field"] == "vin"

    malformed = _purchase(client, token, item, vin="WVWZZZ1KZAW00446O")  # O for 0: no VIN, 17 characters
    assert malformed.status_code == 422, malformed.text

    db_session.expire_all()
    assert db_session.get(StockItem, uuid.UUID(item["id"])).purchase_price is None


def test_an_implausible_price_is_never_refused(client, db_session):
    """Anto, Q1: the dealer can always save. The figure from the ticket
    (CHF 5'490'055'900) and one far below the list price both save."""

    token = _token(client)
    item = _create(client, db_session, token, listPrice="25000.00")

    bought = _purchase(client, token, item, purchasePrice="1.00")
    assert bought.status_code == 200, bought.text
    body = bought.json()

    patched = client.patch(
        f"/v1/inventory/stock-items/{item['id']}",
        json={"effectivePrice": "5490055900.00"},
        headers=_auth(token, **{"If-Match": str(body["version"])}),
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["effectivePrice"] == "5490055900.00"


def test_a_stock_price_at_or_below_zero_is_refused_on_create_and_patch(client, db_session):
    token = _token(client)
    configuration_id = stock_configuration_id(db_session, token)
    created = client.post(
        "/v1/inventory/stock-items",
        json={"vehicleLabel": "VW Golf", "condition": "used", "configurationId": configuration_id, "listPrice": "-500"},
        headers=_auth(token),
    )
    assert _refusal(created) == {"reason": "price_not_positive", "field": "listPrice"}

    item = _create(client, db_session, token, listPrice="25000.00")
    for field in ("listPrice", "effectivePrice"):
        patched = client.patch(
            f"/v1/inventory/stock-items/{item['id']}",
            json={field: "0"},
            headers=_auth(token, **{"If-Match": str(item["version"])}),
        )
        assert _refusal(patched) == {"reason": "price_not_positive", "field": field}

    # Clearing a price is not a price at zero.
    cleared = client.patch(
        f"/v1/inventory/stock-items/{item['id']}",
        json={"effectivePrice": None},
        headers=_auth(token, **{"If-Match": str(item["version"])}),
    )
    assert cleared.status_code == 200, cleared.text


def test_a_reserved_cars_price_changes_and_its_read_names_the_contract(client, db_session):
    """Warned on screen, never refused: the read carries the reserving
    contract and its number, from Stock's own projection of Sales' contracts."""

    token = _token(client)
    item = _create(client, db_session, token, listPrice="25000.00")
    contract_id = uuid.uuid4()
    stored = db_session.get(StockItem, uuid.UUID(item["id"]))
    reserve_and_flush(db_session, item=stored, contract_id=contract_id)
    apply_contract_fact(
        db_session,
        ContractFact(
            tenant_id=stored.tenant_id, contract_id=contract_id, status=ProjectedContractStatus.CONFIRMED,
            contract_label="V-2026-0042", stock_item_id=stored.id,
        ),
        observed_at=dt.datetime.now(dt.UTC),
    )
    db_session.commit()

    read = client.get(f"/v1/inventory/stock-items/{item['id']}", headers=_auth(token)).json()
    assert read["reservationState"] == "reserved"
    assert read["reservedByContractId"] == str(contract_id)
    assert read["reservedByContractNumber"] == "V-2026-0042"

    patched = client.patch(
        f"/v1/inventory/stock-items/{item['id']}",
        json={"listPrice": "26000.00"},
        headers=_auth(token, **{"If-Match": str(read["version"])}),
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["listPrice"] == "26000.00"
    assert patched.json()["reservedByContractNumber"] == "V-2026-0042"

    listed = client.get("/v1/inventory/stock-items", headers=_auth(token)).json()["items"]
    assert [row["reservedByContractNumber"] for row in listed] == ["V-2026-0042"]


def test_an_unreserved_car_names_no_contract(client, db_session):
    token = _token(client)
    item = _create(client, db_session, token)

    assert item["reservedByContractId"] is None
    assert item["reservedByContractNumber"] is None


# --- Q2: landed cost is Wagenbuch lines ------------------------------------


def test_nebenkosten_book_a_landed_cost_line_that_the_storno_reverses(client, db_session):
    token = _token(client)
    item = _create(client, db_session, token)

    bought = _purchase(client, token, item, additionalCosts="650.00")
    assert bought.status_code == 200, bought.text
    body = bought.json()
    assert "landedCost" not in body

    lines = _ledger(client, token, item["id"])
    by_category = {(line["category"], Decimal(line["amount"])) for line in lines}
    assert by_category == {("einstandspreis", Decimal("8000.00")), ("landed_cost", Decimal("650.00"))}
    assert all(line["isAuto"] for line in lines)

    storno = client.post(
        f"/v1/inventory/stock-items/{item['id']}/purchase/storno",
        json={"reason": "Falsch erfasst"},
        headers=_auth(token, **{"If-Match": str(body["version"])}),
    )
    assert storno.status_code == 200, storno.text
    totals: dict[str, Decimal] = {}
    for line in _ledger(client, token, item["id"]):
        totals[line["category"]] = totals.get(line["category"], Decimal(0)) + Decimal(line["amount"])
    assert totals == {"einstandspreis": Decimal(0), "landed_cost": Decimal(0)}


def test_no_nebenkosten_or_zero_book_no_landed_cost_line(client, db_session):
    token = _token(client)
    for extra in ({}, {"additionalCosts": "0.00"}):
        item = _create(client, db_session, token)
        bought = _purchase(client, token, item, vin=unique_vin(), **extra)
        assert bought.status_code == 200, bought.text
        assert [line["category"] for line in _ledger(client, token, item["id"])] == ["einstandspreis"]


def test_the_retired_landed_cost_figure_is_gone_from_the_contract(client, db_session):
    token = _token(client)
    item = _create(client, db_session, token)

    assert "landedCost" not in item
    legacy = _purchase(client, token, item, landedCost="9000.00")  # an unknown field is ignored, as on every body
    assert legacy.status_code == 200, legacy.text
    assert [line["category"] for line in _ledger(client, token, item["id"])] == ["einstandspreis"]

    sorted_by_it = client.get("/v1/inventory/stock-items?sort=landedCost", headers=_auth(token))
    assert sorted_by_it.status_code == 422, sorted_by_it.text
