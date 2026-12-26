"""KAN-1205 (UIR-02; Anto, 22.12.2026, answer 4 «A») — the key figures above the stock list:
«Fahrzeuge», «Lagerwert» (the sum of purchase prices), «Preise» (the sum of sale prices), «Ø Tage»
and «Über 120 T.» over every car the list holds with its search and filters, not a page of them;
«Lagerwert» withheld from a role reading Bestand «ohne Preise». And «Kundenansicht»'s search
(`searchIn=vehicle`): only the car's name and colour, what the screen keeps. Over HTTP, on Postgres.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.core.auth import AccessRole
from app.inventory.models.stock_item import StockItem
from tests.inventory.test_kan1265_cost_basis_margin import _car, _session
from tests.platform.test_kan872_role_read_access import _betrieb, _headers, _manager, _set
from tests.stock_support import swiss_days_ago

I, F = AccessRole.INVENTORY, AccessRole.FINANCE
FIGURES = "/v1/inventory/stock-items/figures"
ZURICH = ZoneInfo("Europe/Zurich")


def _shape(engine, item_id: str, *, days_on_lot: int | None = None, colour: str | None = None, label: str | None = None) -> None:
    session = _session(engine)
    try:
        item = session.get(StockItem, uuid.UUID(item_id))
        if days_on_lot is not None:
            item.in_stock_at = swiss_days_ago(days_on_lot)
            # KAN-1319: a bought car's Standtage count from its purchase date, so it moves too.
            if item.purchase_date is not None:
                item.purchase_date = dt.datetime.now(ZURICH).date() - dt.timedelta(days=days_on_lot)
        if colour is not None:
            item.exterior_colour = colour
        if label is not None:
            item.vehicle_label = label
        session.commit()
    finally:
        session.close()


def _stock(client, engine) -> tuple[str, dict[str, str]]:
    """Four cars: three bought (20'000, 15'000, 10'000) on the lot 10, 130 and 200 days, the third
    without a sale price; one in the pipeline (not bought, no days) priced 30'000."""

    dealership_id = _betrieb(client, engine)
    cars = {
        "fresh": _car(engine, dealership_id, purchase_price="20000.00", sale_price="25000.00"),
        "old": _car(engine, dealership_id, purchase_price="15000.00", sale_price="19000.00"),
        "older": _car(engine, dealership_id, purchase_price="10000.00", sale_price=None),
        "pipeline": _car(engine, dealership_id, purchase_price=None, sale_price="30000.00"),
    }
    _shape(engine, cars["fresh"], days_on_lot=10, colour="Delfingrau Metallic", label="VW Golf VIII")
    _shape(engine, cars["old"], days_on_lot=130, colour="Rot", label="Škoda Octavia")
    _shape(engine, cars["older"], days_on_lot=200, colour="Schwarz", label="Audi A4")
    _shape(engine, cars["pipeline"], colour="Weiss", label="Seat Leon")
    return dealership_id, cars


def _figures(client, headers, **params) -> dict:
    response = client.get(FIGURES, headers=headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_the_figures_count_and_sum_every_car_the_list_holds(client, engine):
    dealership_id, _cars = _stock(client, engine)
    headers = _headers(engine, dealership_id, I)

    assert _figures(client, headers) == {
        "vehicles": 4,
        "stockValue": "45000.00",
        "prices": "74000.00",
        # (10 + 130 + 200) / 3; the pipeline car has no days on the lot.
        "averageDaysInStock": 113,
        "overRedDays": 2,
        # KAN-1327: 5,000 + 4,000 of 44,000, for the two bought cars with a price (private sellers', so
        # the Betrieb without a VAT rate has their margin too).
        "margin": "9000.00",
        "marginPercent": "20.5",
    }


def test_the_figures_follow_the_lists_filters_and_search(client, engine):
    dealership_id, _cars = _stock(client, engine)
    headers = _headers(engine, dealership_id, I)

    # The view «Lange an Lager»: from day 121.
    assert _figures(client, headers, filter="daysInStock:atLeast:121") == {
        "vehicles": 2, "stockValue": "25000.00", "prices": "19000.00", "averageDaysInStock": 165, "overRedDays": 2, "margin": "4000.00", "marginPercent": "21.1",
    }
    # The view «Ohne Preis», and a search on top.
    assert _figures(client, headers, filter="effectivePrice:isEmpty")["vehicles"] == 1
    assert _figures(client, headers, q="golf") == {
        "vehicles": 1, "stockValue": "20000.00", "prices": "25000.00", "averageDaysInStock": 10, "overRedDays": 0, "margin": "5000.00", "marginPercent": "20.0",
    }
    # Nothing found: zeros, and no average.
    assert _figures(client, headers, q="Ferrari") == {
        "vehicles": 0, "stockValue": "0.00", "prices": "0.00", "averageDaysInStock": None, "overRedDays": 0, "margin": None, "marginPercent": None,
    }
    # The list's refusals hold here too.
    assert client.get(FIGURES, headers=headers, params={"filter": "nope:is:x"}).status_code == 422


def test_lagerwert_is_withheld_from_a_reader_of_bestand_ohne_preise(client, engine):
    dealership_id, _cars = _stock(client, engine)
    manager = _manager(engine, dealership_id)
    reader = _headers(engine, dealership_id, AccessRole.AUDITOR)

    assert _figures(client, reader)["stockValue"] == "45000.00"
    stored = _set(client, dealership_id, manager, "auditor", "stock", may_read=True, with_prices=False)
    assert stored.status_code == 200, stored.text

    figures = _figures(client, reader)
    assert figures["stockValue"] is None
    assert figures["vehicles"] == 4 and figures["prices"] == "74000.00"
    # Nor can the reader narrow the figures by the purchase price it may not see (ADR-370).
    refused = client.get(FIGURES, headers=reader, params={"filter": "purchasePrice:atLeast:12000"})
    assert refused.status_code == 422, refused.text


def test_another_betriebs_cars_are_never_counted(client, engine):
    ours, _cars = _stock(client, engine)
    theirs = _betrieb(client, engine, name="Garage Fremd AG")
    _car(engine, theirs, purchase_price="99000.00", sale_price="99000.00")

    assert _figures(client, _headers(engine, ours, I))["vehicles"] == 4
    assert _figures(client, _headers(engine, theirs, I))["vehicles"] == 1


def test_the_customer_views_search_looks_only_at_the_cars_name_and_colour(client, engine):
    dealership_id, cars = _stock(client, engine)
    headers = _headers(engine, dealership_id, I)

    def found(**params) -> set[str]:
        response = client.get("/v1/inventory/stock-items", headers=headers, params={"limit": 50, **params})
        assert response.status_code == 200, response.text
        return {row["id"] for row in response.json()["items"]}

    session = _session(engine)
    try:
        golf = session.get(StockItem, uuid.UUID(cars["fresh"]))
        stock_number, vin = golf.stock_number, golf.vin
    finally:
        session.close()

    # By name and by colour, in either search.
    assert found(q="golf", searchIn="vehicle") == {cars["fresh"]}
    assert found(q="delfingrau", searchIn="vehicle") == {cars["fresh"]}
    # «Kundenansicht» searches the car's name and colour only (the ticket's plan): never the VIN, which it
    # hides, nor the stock number, which it shows but a customer would not type.
    assert found(q=stock_number) == {cars["fresh"]}
    assert found(q=stock_number, searchIn="vehicle") == set()
    assert found(q=vin[-8:]) == {cars["fresh"]}
    assert found(q=vin[-8:], searchIn="vehicle") == set()
    # The figures take the same scope, and an unknown one is refused.
    assert _figures(client, headers, q=stock_number, searchIn="vehicle")["vehicles"] == 0
    assert client.get("/v1/inventory/stock-items", headers=headers, params={"searchIn": "vin"}).status_code == 422
    assert Decimal(_figures(client, headers, q="rot", searchIn="vehicle")["prices"]) == Decimal("19000.00")


def test_the_used_cars_facts_are_columns_that_sort_and_filter(client, engine):
    """KAN-1263's facts are stored fields, so the stock list carries them as columns hidden by default
    (ADR-060; Anto's «everything else hidden but available»)."""

    dealership_id, cars = _stock(client, engine)
    headers = _headers(engine, dealership_id, I)
    session = _session(engine)
    try:
        for key, owners, complete, mfk in (("fresh", 1, True, dt.date(2025, 5, 2)), ("old", 3, False, None)):
            item = session.get(StockItem, uuid.UUID(cars[key]))
            item.previous_owner_count, item.service_book_complete, item.last_mfk_date = owners, complete, mfk
            item.internal_note = "Kratzer hinten links" if key == "old" else None
        session.commit()
    finally:
        session.close()

    schema = client.get("/v1/inventory/stock-items/grid-schema", headers=headers).json()
    columns = {c["field"]: c for c in schema["fields"]}
    for field in ("lastMfkDate", "previousOwnerCount", "serviceBookComplete", "internalNote"):
        assert columns[field]["defaultVisible"] is False

    def ids(**params) -> list[str]:
        response = client.get("/v1/inventory/stock-items", headers=headers, params={"limit": 50, **params})
        assert response.status_code == 200, response.text
        return [row["id"] for row in response.json()["items"]]

    assert ids(filter="serviceBookComplete:is:true") == [cars["fresh"]]
    assert ids(filter="previousOwnerCount:atLeast:2") == [cars["old"]]
    assert ids(filter="internalNote:contains:kratzer") == [cars["old"]]
    assert ids(sort="previousOwnerCount:desc")[:2] == [cars["old"], cars["fresh"]]
    rows = client.get("/v1/inventory/stock-items", headers=headers, params={"filter": "lastMfkDate:isEmpty"}).json()["items"]
    assert cars["fresh"] not in {row["id"] for row in rows}
