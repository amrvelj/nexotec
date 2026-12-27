"""KAN-1265 PR 14b-1 (Anto, 27.12.2026, ruling yy): «Einkauf · intern» names the car's «Nebenkosten», so the
stock read carries them as `landedCostTotal` — the sum of the car's Wagenbuch `landed_cost` lines as the cost
basis adds it (`services/margin.py`, the same query), never a stored figure (ADR-254). Over HTTP, on Postgres.

- A bought car: every `landed_cost` line, the purchase's «Nebenkosten» and those booked by hand; CHF 0 without one.
- A car not bought, or stornoed: null, as its cost basis.
- A Bestand figure (`STOCK_FIGURE`, as the purchase price): null for a reader of Bestand «ohne Preise», whatever
  Verkauf allows; not on the group read (ADR-029, ADR-055).
"""

from __future__ import annotations

import re
import uuid
from decimal import Decimal

from sqlalchemy import event

from app.core.auth import AccessRole
from app.inventory.models.stock_item import StockItem
from app.inventory.schemas.group_listing import StockItemGroupRead
from app.inventory.schemas.purchase import PurchaseStornoRequest
from app.inventory.services.purchase import storno_purchase
from tests.inventory.test_kan1265_cost_basis_margin import _book_landed_cost, _car, _session, _set_vat_rate
from tests.platform.test_kan872_role_read_access import _betrieb, _headers, _manager, _set

I = AccessRole.INVENTORY


def _landed(client, headers, item_id: str):
    response = client.get(f"/v1/inventory/stock-items/{item_id}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["landedCostTotal"]


def test_a_bought_car_carries_every_landed_cost_line_the_cost_basis_adds(client, engine):
    dealership_id = _betrieb(client, engine)
    _set_vat_rate(engine, dealership_id, Decimal("8.10"))
    headers = _headers(engine, dealership_id, I)
    item_id = _car(engine, dealership_id, additional_costs="300.00")
    _book_landed_cost(engine, item_id, "200.00")  # booked by hand

    assert _landed(client, headers, item_id) == "500.00"
    body = client.get(f"/v1/inventory/stock-items/{item_id}", headers=headers).json()
    assert Decimal(body["costBasis"]) == Decimal(body["purchasePrice"]) + Decimal(body["landedCostTotal"])

    without = _car(engine, dealership_id)
    assert _landed(client, headers, without) == "0.00"


def test_a_car_not_bought_or_stornoed_has_none(client, engine):
    dealership_id = _betrieb(client, engine)
    headers = _headers(engine, dealership_id, I)
    assert _landed(client, headers, _car(engine, dealership_id, purchase_price=None)) is None

    stornoed = _car(engine, dealership_id, additional_costs="300.00")
    session = _session(engine)
    try:
        storno_purchase(
            session,
            item=session.get(StockItem, uuid.UUID(stornoed)),
            data=PurchaseStornoRequest(reason="Falsch erfasst"),
            actor_id=uuid.uuid4(),
        )
    finally:
        session.close()
    assert _landed(client, headers, stornoed) is None


def test_it_is_a_bestand_figure_withheld_without_its_prices(client, engine):
    """Bestand «ohne Preise» withholds it, as the purchase price, even while Verkauf «mit Preisen» keeps the cost
    basis (a `MARGIN_FIGURE`, the looser setting deciding)."""

    dealership_id = _betrieb(client, engine)
    manager = _manager(engine, dealership_id)
    item_id = _car(engine, dealership_id, additional_costs="300.00")
    reader = _headers(engine, dealership_id, AccessRole.AUDITOR)
    assert _landed(client, reader, item_id) == "300.00"

    stored = _set(client, dealership_id, manager, "auditor", "stock", may_read=True, with_prices=False)
    assert stored.status_code == 200, stored.text
    body = client.get(f"/v1/inventory/stock-items/{item_id}", headers=reader).json()
    assert body["landedCostTotal"] is None and body["purchasePrice"] is None
    assert body["costBasis"] == "20300.00"
    assert _landed(client, manager, item_id) == "300.00"


def test_the_group_read_has_no_landed_cost():
    assert "landed_cost_total" not in StockItemGroupRead.model_fields


def test_a_page_reads_the_landed_costs_once_for_both_figures(client, engine):
    """The cost basis and `landedCostTotal` come from one ledger query for the page."""

    dealership_id = _betrieb(client, engine)
    headers = _headers(engine, dealership_id, I)
    for _ in range(3):
        _car(engine, dealership_id, additional_costs="300.00")
    ledger = re.compile(r"\bFROM stock_item_ledger\b")
    statements: list[str] = []

    def _record(_conn, _cursor, statement, *_args):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", _record)
    try:
        listed = client.get("/v1/inventory/stock-items?limit=50", headers=headers)
    finally:
        event.remove(engine, "before_cursor_execute", _record)
    assert listed.status_code == 200, listed.text
    assert [row["landedCostTotal"] for row in listed.json()["items"]] == ["300.00"] * 3
    assert sum(bool(ledger.search(s)) for s in statements) == 1
