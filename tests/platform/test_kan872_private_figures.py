"""KAN-872 PR-3 (ADR-348, ADR-370; Dealer Administration PRD, «Read access per role»): a role that
reads a module «ohne Preise» gets its private figures as null — never a hidden column.

- The walk: every figure-like field reachable from any route's response is marked as a private
  figure, or declared public here with its reason; every route that answers a marked figure
  passes a module read gate (the one place that sets what the request withholds); a marked field
  is nullable in the contract.
- Through the API: Bestand, Verkauf and Bewertungen «ohne Preise» return the purchase price, the
  Wagenbuch figures, the discount and the valuation as null, the public prices as they are; «mit
  Preisen», the manager and a module read with prices see them. «Darf lesen, ohne Preise» is
  accepted now.
- A copy that is stored keeps the figure whoever's request writes it.
"""

from __future__ import annotations

import datetime as dt
import re
import uuid
from decimal import Decimal
from typing import Annotated

import pytest
from pydantic import BaseModel

from app.core.auth import AccessRole
from app.core.permissions import (
    MARGIN_FIGURE,
    SALES_FIGURE,
    STOCK_FIGURE,
    VALUATION_FIGURE,
    WORKSHOP_FIGURE,
    ReadModule,
    ReadSetting,
    modules_without_prices,
)
from app.core.private_figures import PrivateFigure, full_figures, reset_withheld, withholding
from app.inventory.models.stock_item import StockItem, StockItemCondition
from app.inventory.models.stock_item_ledger import LedgerCategory
from app.inventory.schemas.stock_item import StockItemCreate
from app.inventory.services.ledger import record_cost
from tests.platform.test_kan872_role_read_access import _app_routes, _betrieb, _headers, _manager, _modules_of, _set
from tests.private_figure_walk import carries_decimal, figure_fields
from tests.stock_support import create_in_stock_item
from tests.vin_support import unique_vin

S, I, F, T = AccessRole.SALES, AccessRole.INVENTORY, AccessRole.FINANCE, AccessRole.TECHNICIAN
STOCK, SALES, VALUATIONS, WORKSHOP = ReadModule.STOCK, ReadModule.SALES, ReadModule.VALUATIONS, ReadModule.WORKSHOP

# A field name that names a private figure (the PRD's table: purchase price, landed cost, Wagenbuch
# figures, margin, discount granted, commission, trade-in purchase price, valuations, cost of parts).
_FIGURE_NAME = re.compile(
    r"purchase|cost|margin|commission|discount|valuation|final_offer|provider_value|exchange|sale_price"
    r"|einstandspreis|landed|input_tax_amount|residual|deduction|markup"
)

# Figure-like fields a reader sees «ohne Preise» too, each with its reason. A new figure-like field
# fails the walk until it is marked or listed here.
PUBLIC = {
    "BillingRead.cost_ceiling": "the customer's own «Kostendach», on the order the customer signs",
    "ServiceOrderRead.cost_ceiling": "the customer's own «Kostendach», on the order the customer signs",
    "ServiceOrderSummary.cost_ceiling": "the customer's own «Kostendach», on the order the customer signs",
    "OfferRead.total_before_discount": "a price the customer sees on the offer (PRD: those stay)",
    "ContractRead.total_before_discount": "a price the customer sees on the contract (PRD: those stay)",
    "EffectiveProfileRead.financing_residual_value_chf": "the financing example the website publishes",
    "PublishingProfileRead.financing_residual_value_chf": "the financing example the website publishes",
    "LocationOverrideRead.financing_residual_value_chf": "the financing example the website publishes",
    "PartsArticleGroupRead.markup_percent": "a pricing rule of the parts desk, no figure of a part",
    "PartsArticleSummary.purchase_unit_content": "a quantity (stock units per purchase unit), no money",
    "PartsArticleRead.purchase_unit_content": "a quantity (stock units per purchase unit), no money",
}


def _walk():
    """(route path, field path, field name, type, mark, covered by a marked parent)."""

    out = []
    for path, route in _app_routes():
        if route.response_model is None:
            continue
        marked_prefixes: list[str] = []
        for field_path, name, annotation, mark in figure_fields(route.response_model):
            covered = any(field_path.startswith(p) for p in marked_prefixes)
            if mark is not None:
                marked_prefixes.append(field_path + ">")
            out.append((path, route, field_path, name, annotation, mark, covered))
    return out


def test_every_figure_reachable_from_a_route_is_marked_or_declared_public():
    walked = _walk()
    assert len({p for p, *_ in walked}) > 300  # the walk sees the API; it is not vacuous
    unmarked = sorted(
        {
            field_path.split(">")[-1]
            for _path, _route, field_path, name, annotation, mark, covered in walked
            if mark is None
            and not covered
            and carries_decimal(annotation)
            and _FIGURE_NAME.search(name)
            and field_path.split(">")[-1] not in PUBLIC
        }
    )
    assert unmarked == [], f"private figures neither marked nor declared public: {unmarked}"
    marked = {field_path.split(">")[-1] for *_x, field_path, _n, _a, mark, _c in walked if mark is not None}
    for expected in (
        "StockItemRead.purchase_price",
        "LedgerEntryRead.amount",
        "OfferRead.margin",
        "OfferRead.discount_amount",
        "ContractRead.trade_in_purchase_price",
        "DealRead.margin",
        "ValuationRead.final_offer",
        "StockItemValuationRead.final_offer",
        "PositionRead.cost",
        "PartsArticleLocationRead.purchase",
    ):
        assert expected in marked, expected
    # A name listed public must still exist, so the list cannot rot into a blanket pass.
    reached = {field_path.split(">")[-1] for *_x, field_path, _n, _a, _m, _c in walked}
    assert set(PUBLIC) <= reached, set(PUBLIC) - reached


def test_every_route_answering_a_marked_figure_passes_a_module_read_gate():
    """The gate is what tells the response what to withhold: a route without it would send every
    figure to whoever reads it."""

    ungated = sorted(
        {
            f"{','.join(sorted(route.methods))} {path}"
            for path, route, _fp, _n, _a, mark, _c in _walk()
            if mark is not None and not _modules_of(route) & {STOCK, SALES, VALUATIONS, WORKSHOP}
        }
    )
    assert ungated == []
    gated = {path for path, _r, _fp, _n, _a, mark, _c in _walk() if mark is not None}
    assert len(gated) > 20


def test_a_private_figure_is_nullable_in_the_contract_and_keeps_its_type():
    from app.main import app

    schemas = app.openapi()["components"]["schemas"]
    for schema, field in (("StockItemRead", "purchasePrice"), ("LedgerEntryRead", "amount"), ("ValuationRead", "finalOffer")):
        prop = schemas[schema]["properties"][field]
        types = {option.get("type") for option in prop.get("anyOf", [prop])}
        assert types == {"string", "null"}, (schema, field, prop)

    with pytest.raises(TypeError, match="nullable"):

        class _NotNullable(BaseModel):
            figure: Annotated[Decimal, PrivateFigure("stock")]


class _Line(BaseModel):
    unit_cost: Decimal


class _Answer(BaseModel):
    purchase_price: Annotated[Decimal | None, STOCK_FIGURE]
    margin: Annotated[Decimal | None, MARGIN_FIGURE] = None
    discount: Annotated[Decimal | None, SALES_FIGURE] = None
    valuation: Annotated[Decimal | None, VALUATION_FIGURE] = None
    cost: Annotated[_Line | None, WORKSHOP_FIGURE] = None
    list_price: Decimal | None = None
    lines: list[_Answer] = []


def test_a_figure_is_withheld_when_any_module_it_names_is_withheld_and_only_then():
    answer = _Answer(
        purchase_price=Decimal("20000.00"), margin=Decimal("3000.00"), discount=Decimal("500.00"),
        valuation=Decimal("18000.00"), cost=_Line(unit_cost=Decimal("4.00")), list_price=Decimal("25000.00"),
    )
    nested = _Answer(purchase_price=Decimal("1.00"), lines=[answer])

    assert answer.model_dump(mode="json")["purchase_price"] == "20000.00"  # outside a request: as it is
    token = withholding({"sales"})
    try:
        dumped = nested.model_dump(mode="json")
    finally:
        reset_withheld(token)
    line = dumped["lines"][0]
    assert (line["purchase_price"], line["margin"], line["discount"], line["valuation"]) == ("20000.00", None, None, None)
    assert line["cost"] == {"unit_cost": "4.00"} and line["list_price"] == "25000.00"
    assert set(line) == set(answer.model_dump()), "the keys stay: no hidden column"

    token = withholding({"workshop"})
    try:
        assert answer.model_dump(mode="json")["cost"] is None
        with full_figures():  # a stored copy keeps the figure
            assert answer.model_dump(mode="json")["cost"] == {"unit_cost": "4.00"}
        assert answer.model_dump(mode="json")["cost"] is None
    finally:
        reset_withheld(token)


def test_what_a_principal_withholds_is_every_module_it_does_not_read_with_prices():
    closed = ReadSetting(may_read=False, with_prices=False)
    without = ReadSetting(may_read=True, with_prices=False)
    assert modules_without_prices(roles=frozenset({S}), is_dealer_manager=True, settings={(S, STOCK): without}) == frozenset()
    assert modules_without_prices(roles=frozenset({AccessRole.PLATFORM_ADMIN}), is_dealer_manager=False) == frozenset()
    # The defaults withhold nothing a role reads today: a seller reads Bestand, Verkauf and
    # Bewertungen with prices; finance reads Werkstatt without (no purchase price today).
    assert modules_without_prices(roles=frozenset({S}), is_dealer_manager=False) == {WORKSHOP}
    assert WORKSHOP in modules_without_prices(roles=frozenset({F}), is_dealer_manager=False)
    assert STOCK not in modules_without_prices(roles=frozenset({F}), is_dealer_manager=False)
    assert {STOCK, SALES, VALUATIONS, WORKSHOP} <= modules_without_prices(roles=frozenset({T}), is_dealer_manager=False)
    settings = {(S, STOCK): without, (S, VALUATIONS): closed}
    assert modules_without_prices(roles=frozenset({S}), is_dealer_manager=False, settings=settings) == {
        STOCK,
        VALUATIONS,
        WORKSHOP,
    }
    # Several roles: with prices if any role has them.
    assert STOCK not in modules_without_prices(roles=frozenset({S, I}), is_dealer_manager=False, settings=settings)


# --- through the API -----------------------------------------------------------------------------


def _stock_car(engine, dealership_id: str) -> str:
    from sqlalchemy.orm import sessionmaker

    session = sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        item = create_in_stock_item(
            session,
            tenant_id=uuid.UUID(dealership_id),
            data=StockItemCreate(vehicle_label="Škoda Octavia", condition=StockItemCondition.USED, vin=unique_vin()),
        )
        item.list_price = Decimal("24900.00")
        item.purchase_price = Decimal("19500.00")
        item.valuation_ref_amount = Decimal("18800.00")
        record_cost(
            session,
            item=item,
            category=LedgerCategory.AUFBEREITUNG,
            amount=Decimal("450.00"),
            occurred_at=dt.datetime.now(dt.UTC),
            source_ref=f"test:{uuid.uuid4()}",
            actor_id=None,
        )
        session.commit()
        return str(item.id)
    finally:
        session.close()


def test_bestand_ohne_preise_returns_the_purchase_price_the_wagenbuch_and_the_valuation_as_null(client, engine):
    dealership_id = _betrieb(client, engine)
    manager = _manager(engine, dealership_id)
    item_id = _stock_car(engine, dealership_id)
    seller = _headers(engine, dealership_id, S)

    before = client.get(f"/v1/inventory/stock-items/{item_id}", headers=seller).json()
    assert (before["purchasePrice"], before["valuationRefAmount"]) == ("19500.00", "18800.00")

    stored = _set(client, dealership_id, manager, "sales", "stock", may_read=True, with_prices=False)
    assert stored.status_code == 200, stored.text  # accepted now (the interim 422 of PR-2 is gone)

    item = client.get(f"/v1/inventory/stock-items/{item_id}", headers=seller)
    assert item.status_code == 200, item.text
    body = item.json()
    assert body["purchasePrice"] is None and body["valuationRefAmount"] is None
    assert body["notionalInputTaxAmount"] is None
    assert body["listPrice"] == "24900.00"  # the public price stays
    listed = client.get("/v1/inventory/stock-items?limit=50", headers=seller).json()["items"]
    assert [i["purchasePrice"] for i in listed if i["id"] == item_id] == [None]
    ledger = client.get(f"/v1/inventory/stock-items/{item_id}/ledger-entries", headers=seller)
    assert ledger.status_code == 200, ledger.text
    entries = ledger.json()["items"]
    assert entries and all(e["amount"] is None for e in entries)
    assert {e["category"] for e in entries} == {"aufbereitung"}  # the row is read, only its figure is not

    # The manager, and a role reading Bestand with prices, see every figure.
    for headers in (manager, _headers(engine, dealership_id, I)):
        seen = client.get(f"/v1/inventory/stock-items/{item_id}", headers=headers).json()
        assert seen["purchasePrice"] == "19500.00"
        assert client.get(f"/v1/inventory/stock-items/{item_id}/ledger-entries", headers=headers).json()["items"][0][
            "amount"
        ] == "450.00"

    # Back «mit Preisen»: shown again.
    _set(client, dealership_id, manager, "sales", "stock", may_read=True, with_prices=True)
    assert client.get(f"/v1/inventory/stock-items/{item_id}", headers=seller).json()["purchasePrice"] == "19500.00"


def test_bewertungen_ohne_preise_returns_every_valuation_figure_as_null(client, engine):
    dealership_id = _betrieb(client, engine)
    manager = _manager(engine, dealership_id)
    seller = _headers(engine, dealership_id, S)
    created = client.post(
        "/v1/valuations",
        json={"vin": unique_vin(), "vehicleMake": "VW", "vehicleModel": "Golf", "finalOffer": "12000.00", "source": "manual"},
        headers=_headers(engine, dealership_id, I),
    )
    assert created.status_code == 201, created.text
    valuation_id = created.json()["id"]

    assert _set(client, dealership_id, manager, "sales", "valuations", may_read=True, with_prices=False).status_code == 200
    read = client.get(f"/v1/valuations/{valuation_id}", headers=seller)
    assert read.status_code == 200, read.text
    assert read.json()["finalOffer"] is None
    assert read.json()["vehicleMake"] == "VW"
    listed = client.get("/v1/valuations?limit=50", headers=seller).json()["items"]
    assert [v["finalOffer"] for v in listed if v["id"] == valuation_id] == [None]
    assert client.get(f"/v1/valuations/{valuation_id}", headers=manager).json()["finalOffer"] == "12000.00"


def test_verkauf_ohne_preise_returns_the_discount_as_null_and_the_customers_prices_as_they_are(client, engine):
    from tests.identity_support import create_dealership, create_user
    from tests.platform.test_user_deactivation import _as, _offer_for

    dealership_id = create_dealership(client)
    seller = create_user(client, dealership_id, firstName="Sara", lastName="Seller")
    offer = _offer_for(client, seller)
    patched = client.patch(
        f"/v1/sales/offers/{offer['id']}",
        json={"vehicleSource": "manual", "vehicleLabel": "Škoda Octavia", "manualBasePrice": "30000.00",
              "discountType": "amount", "discountValue": "1500.00"},
        headers={**_as(seller), "If-Match": str(offer["version"])},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["discountAmount"] == "1500.00"

    manager = _manager(engine, dealership_id)
    reader = _headers(engine, dealership_id, I)
    assert _set(client, dealership_id, manager, "inventory", "sales", may_read=True, with_prices=False).status_code == 200

    body = client.get(f"/v1/sales/offers/{offer['id']}", headers=reader)
    assert body.status_code == 200, body.text
    read = body.json()
    assert (read["discountValue"], read["discountAmount"], read["margin"], read["costBasis"]) == (None, None, None, None)
    assert read["grossPrice"] == patched.json()["grossPrice"] and read["grossPrice"] is not None
    assert read["discountType"] == "amount"
    # The seller reads Verkauf with prices (the setting is the inventory role's).
    assert client.get(f"/v1/sales/offers/{offer['id']}", headers=_as(seller)).json()["discountAmount"] == "1500.00"


def test_a_stored_answer_keeps_the_figure_whoever_stored_it(client, engine):
    """`inventory.set_valuation_ref` keeps its answer for a replay: it is the figure itself, never
    the null a without-prices request is answered with."""

    from sqlalchemy.orm import sessionmaker

    from app.core.idempotency_model import IdempotencyRecord
    from app.inventory.public import set_valuation_ref

    tenant = uuid.UUID(_betrieb(client, engine))
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        item = create_in_stock_item(
            session,
            tenant_id=tenant,
            data=StockItemCreate(vehicle_label="Seat Leon", condition=StockItemCondition.USED, vin=unique_vin()),
        )
        session.commit()
        token = withholding({"valuations", "stock", "sales"})
        try:
            answer = set_valuation_ref(
                session, tenant_id=tenant, stock_item_id=item.id, valuation_id=uuid.uuid4(),
                amount=Decimal("15000.00"), valued_at=dt.datetime.now(dt.UTC), source="manual",
                idempotency_key=f"k-{uuid.uuid4()}",
            )
        finally:
            reset_withheld(token)
        assert answer.amount == Decimal("15000.00")
        kept = session.query(IdempotencyRecord).filter(IdempotencyRecord.tenant_id == tenant).one()
        assert kept.response_body["amount"] == "15000.00"
        assert session.get(StockItem, item.id).valuation_ref_amount == Decimal("15000.00")
    finally:
        session.close()
