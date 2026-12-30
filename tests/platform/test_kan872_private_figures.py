"""KAN-872 PR-3 (ADR-348, ADR-370; Dealer Administration PRD, «Read access per role»): a role that
reads a module «ohne Preise» gets its private figures as null — never a hidden column.

- The walk: every figure-like field reachable from any route's response is marked as a private
  figure, or declared public here with its reason; every route that answers a marked figure
  passes a module read gate (the one place that sets what the request withholds); a marked field
  is nullable in the contract.
- The looser setting decides (Anto, 24.12.2026, Q2): a figure is withheld only when every module
  its mark names is «ohne Preise» or closed for the reader; read with prices in one, it is shown
  everywhere.
- Through the API: Bestand, Verkauf and Bewertungen «ohne Preise» return the purchase price, the
  Wagenbuch figures, the margin and the valuation as null, the customer's prices — the discount
  included (Q3 A) — as they are; «mit Preisen», the manager and a module read with prices see them.
  «Darf lesen, ohne Preise» is stored only for a role that writes no row of the module (Q1 A), and
  a person whose only open reading of a module is «ohne Preise» writes nothing there (403).
- The versions' untyped blocks withhold their figures by key; every untyped block on a module's
  route is keyed or declared.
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
from app.core.private_figures import (
    PrivateFigure,
    full_figures,
    private_figure_of,
    private_keys_of,
    reset_withheld,
    withholding,
)
from app.inventory.models.stock_item import StockItem, StockItemCondition
from app.inventory.models.stock_item_ledger import LedgerCategory
from app.inventory.schemas.stock_item import StockItemCreate
from app.inventory.services.ledger import record_cost
from tests.platform.test_kan872_role_read_access import _app_routes, _betrieb, _headers, _manager, _modules_of, _set
from tests.private_figure_walk import carries_decimal, figure_fields
from tests.stock_support import create_in_stock_item
from tests.vin_support import unique_vin

S, I, F, T, AU = AccessRole.SALES, AccessRole.INVENTORY, AccessRole.FINANCE, AccessRole.TECHNICIAN, AccessRole.AUDITOR
STOCK, SALES, VALUATIONS, WORKSHOP = ReadModule.STOCK, ReadModule.SALES, ReadModule.VALUATIONS, ReadModule.WORKSHOP

# A field name that names a private figure (the PRD's table: purchase price, landed cost, Wagenbuch
# figures, margin, discount granted, commission, trade-in purchase price, valuations, cost of parts).
_FIGURE_NAME = re.compile(
    r"purchase|cost|margin|commission|discount|valuation|final_offer|provider_value|exchange|sale_price"
    r"|einstandspreis|landed|input_tax_amount|residual|deduction|markup|trade_in"
)

# Figure-like fields a reader sees «ohne Preise» too, each with its reason. A new figure-like field
# fails the walk until it is marked or listed here.
PUBLIC = {
    "BillingRead.cost_ceiling": "the customer's own «Kostendach», on the order the customer signs",
    "ServiceOrderRead.cost_ceiling": "the customer's own «Kostendach», on the order the customer signs",
    "ServiceOrderSummary.cost_ceiling": "the customer's own «Kostendach», on the order the customer signs",
    # What stands on the customer's offer stays visible in Verkauf «ohne Preise» (Anto, 24.12.2026,
    # KAN-872 Q3 A): the trade-in credit, the totals and the discount granted; that the discount can
    # be worked out from them is accepted. Hidden are margin, cost basis, commission and valuations.
    "OfferRead.trade_in_value": "the customer's trade-in credit on the offer (KAN-872 Q3 A)",
    "ContractRead.trade_in_value": "the customer's trade-in credit on the contract (KAN-872 Q3 A)",
    "OfferRead.discount_value": "the discount granted, on the customer's offer (KAN-872 Q3 A)",
    "OfferRead.discount_amount": "the discount granted, on the customer's offer (KAN-872 Q3 A)",
    "ContractRead.discount_value": "the discount granted, on the customer's contract (KAN-872 Q3 A)",
    "ContractRead.discount_amount": "the discount granted, on the customer's contract (KAN-872 Q3 A)",
    "LineItemRead.discount_value": "an accessory's discount, on the customer's offer (KAN-872 Q3 A)",
    "LineItemRead.discount_resolved_amount": "an accessory's discount, on the customer's offer (KAN-872 Q3 A)",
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


# An untyped block (`dict`, `Any`) on a module's route: the walk cannot see its keys, so each one
# carries a keyed mark (`PrivateFigureKeys`) or is declared here with how its figures are kept out.
UNTYPED = {
    "BillingPackageRead.lines": "the route drops each line's cost without «Einkaufspreise sehen» (`_COST_KEYS`)",
    "HistoryEntryRead.before": "the order history drops the cost without it (`order_read._without_cost`)",
    "HistoryEntryRead.after": "the order history drops the cost without it (`order_read._without_cost`)",
    "ContractTermChoiceRead.titles": "texts",
    "VersionRead.terms": "the legal texts as printed on the customer's contract, no money (KAN-1329)",
    "EquipmentRead.provider_ausstattung": "the provider's equipment codes and texts, no money",
    "DueDateKindRead.name_translations": "texts",
    "DueKindRead.name_translations": "texts",
    "PartsArticleGroupRead.name_translations": "texts",
    "PartsReasonRead.name_translations": "texts",
    "PartsUnitRead.name_translations": "texts",
    "PlannerAbsenceLabelRead.name_translations": "the category's name in the other languages, no money (KAN-1874)",
    "QualificationRead.name_translations": "texts",
    "ServicePackageRead.name_translations": "texts",
    "TechnicianTypeRead.name_translations": "texts",
    "WorkplaceTypeRead.name_translations": "texts",
    "WorkKindRead.name_translations": "texts",
}


def _untyped(annotation) -> bool:
    import types as _types
    import typing as _typing

    origin = _typing.get_origin(annotation)
    if annotation is _typing.Any or annotation is dict:
        return True
    if origin is _typing.Annotated:
        return _untyped(_typing.get_args(annotation)[0])
    if origin is dict:
        return True
    if origin in (_typing.Union, _types.UnionType, list, tuple):
        return any(_untyped(a) for a in _typing.get_args(annotation))
    return False


def test_every_untyped_block_on_a_modules_route_is_keyed_or_declared():
    """The review of 2026-12-15 (F1): the versions' build-up is a plain dict the field walk cannot
    see into, and it carried the discount and the margin to a reader «ohne Preise»."""

    from app.sales.schemas.version import VersionRead

    found = {}
    for _path, route, field_path, _name, annotation, _mark, _covered in _walk():
        if not _modules_of(route) or not _untyped(annotation):
            continue
        owner, field = field_path.split(">")[-1].split(".")
        model = next(m for m in _models_named(route.response_model, owner))
        found[f"{owner}.{field}"] = private_keys_of(model.model_fields[field].metadata)
    undeclared = sorted(name for name, keys in found.items() if keys is None and name not in UNTYPED)
    assert undeclared == [], f"untyped blocks neither keyed nor declared: {undeclared}"
    assert set(UNTYPED) <= set(found), set(UNTYPED) - set(found)
    assert {"VersionRead.pricing", "VersionRead.trade_in", "VersionRead.vehicle_snapshot"} <= {
        name for name, keys in found.items() if keys is not None
    }
    assert "margin" in private_keys_of(VersionRead.model_fields["pricing"].metadata).keys


def _models_named(model, name: str):
    from tests.private_figure_walk import _models_in

    seen: set = set()
    stack = list(_models_in(model))
    while stack:
        cls = stack.pop()
        if cls in seen:
            continue
        seen.add(cls)
        if cls.__name__ == name:
            yield cls
        for info in cls.model_fields.values():
            stack.extend(_models_in(info.annotation))


def test_a_keyed_block_withholds_only_its_keys():
    from app.core.private_figures import PrivateFigureKeys

    class _Version(BaseModel):
        pricing: Annotated[dict, PrivateFigureKeys({"margin": MARGIN_FIGURE, "discountAmount": SALES_FIGURE})]

    version = _Version(pricing={"margin": "3000.00", "discountAmount": "500.00", "grossPrice": "29500.00"})
    assert version.model_dump(mode="json")["pricing"]["margin"] == "3000.00"
    token = withholding({"sales"})
    try:  # the margin is Bestand's too: read there with prices, it stays (the looser setting decides)
        assert version.model_dump(mode="json")["pricing"] == {
            "margin": "3000.00",
            "discountAmount": None,
            "grossPrice": "29500.00",
        }
    finally:
        reset_withheld(token)
    token = withholding({"sales", "stock"})
    try:
        assert version.model_dump(mode="json")["pricing"] == {
            "margin": None,
            "discountAmount": None,
            "grossPrice": "29500.00",
        }
    finally:
        reset_withheld(token)
    token = withholding({"workshop"})
    try:
        assert version.model_dump(mode="json")["pricing"]["margin"] == "3000.00"
    finally:
        reset_withheld(token)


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
    for schema, field in (
        ("StockItemRead", "purchasePrice"),
        ("LedgerEntryRead", "amount"),
        ("ValuationRead", "finalOffer"),
    ):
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


def test_a_figure_is_withheld_only_when_every_module_it_names_is_withheld():
    """Anto, 24.12.2026 (Q2): the looser setting decides. A figure appearing in several modules is
    shown as soon as the reader reads one of them with prices, and then everywhere."""

    answer = _Answer(
        purchase_price=Decimal("20000.00"),
        margin=Decimal("3000.00"),
        discount=Decimal("500.00"),
        valuation=Decimal("18000.00"),
        cost=_Line(unit_cost=Decimal("4.00")),
        list_price=Decimal("25000.00"),
    )
    nested = _Answer(purchase_price=Decimal("1.00"), lines=[answer])

    def seen(*modules: str) -> dict:
        token = withholding(set(modules))
        try:
            return nested.model_dump(mode="json")["lines"][0]
        finally:
            reset_withheld(token)

    assert answer.model_dump(mode="json")["purchase_price"] == "20000.00"  # outside a request: as it is
    line = seen("sales")
    assert (line["purchase_price"], line["margin"], line["discount"], line["valuation"]) == (
        "20000.00",
        "3000.00",  # Bestand read with prices: the margin stays
        None,
        "18000.00",  # Bestand and Bewertungen read with prices: the valuation stays
    )
    assert line["cost"] == {"unit_cost": "4.00"} and line["list_price"] == "25000.00"
    assert set(line) == set(answer.model_dump()), "the keys stay: no hidden column"
    line = seen("sales", "stock")
    assert (line["purchase_price"], line["margin"], line["valuation"]) == (None, None, "18000.00")
    line = seen("sales", "stock", "valuations")
    assert line["valuation"] is None and line["list_price"] == "25000.00"
    line = seen("valuations")
    assert line["valuation"] == "18000.00"  # Bewertungen «ohne Preise» alone hides no valuation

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
    assert (
        modules_without_prices(roles=frozenset({S}), is_dealer_manager=True, settings={(S, STOCK): without})
        == frozenset()
    )
    assert modules_without_prices(roles=frozenset({AccessRole.PLATFORM_ADMIN}), is_dealer_manager=False) == frozenset()
    # The defaults withhold nothing a role reads today: a seller reads Bestand, Verkauf and
    # Bewertungen with prices; finance reads every module with prices (Anto, 24.12.2026), whatever
    # is stored for it.
    assert modules_without_prices(roles=frozenset({S}), is_dealer_manager=False) == {WORKSHOP}
    assert modules_without_prices(roles=frozenset({F}), is_dealer_manager=False) == frozenset()
    assert modules_without_prices(
        roles=frozenset({F}), is_dealer_manager=False, settings={(F, WORKSHOP): closed, (F, STOCK): without}
    ) == frozenset()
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
    seller = _headers(engine, dealership_id, AU)  # the auditor: reads Bestand, writes none of it

    before = client.get(f"/v1/inventory/stock-items/{item_id}", headers=seller).json()
    assert (before["purchasePrice"], before["valuationRefAmount"]) == ("19500.00", "18800.00")

    stored = _set(client, dealership_id, manager, "auditor", "stock", may_read=True, with_prices=False)
    assert stored.status_code == 200, stored.text  # stored now for a role that writes no row of it

    item = client.get(f"/v1/inventory/stock-items/{item_id}", headers=seller)
    assert item.status_code == 200, item.text
    body = item.json()
    assert body["purchasePrice"] is None and body["notionalInputTaxAmount"] is None
    # The valuation is Verkauf's and Bewertungen's too, both read with prices: the looser setting
    # decides (Q2), so it stays on the stock car.
    assert body["valuationRefAmount"] == "18800.00"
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
        assert (
            client.get(f"/v1/inventory/stock-items/{item_id}/ledger-entries", headers=headers).json()["items"][0][
                "amount"
            ]
            == "450.00"
        )

    # Every module that names the valuation «ohne Preise»: withheld on the stock car too.
    for module in ("sales", "valuations"):
        assert _set(client, dealership_id, manager, "auditor", module, may_read=True, with_prices=False).status_code == 200
    assert client.get(f"/v1/inventory/stock-items/{item_id}", headers=seller).json()["valuationRefAmount"] is None

    # Back «mit Preisen»: shown again.
    _set(client, dealership_id, manager, "auditor", "stock", may_read=True, with_prices=True)
    back = client.get(f"/v1/inventory/stock-items/{item_id}", headers=seller).json()
    assert (back["purchasePrice"], back["valuationRefAmount"]) == ("19500.00", "18800.00")


def test_bewertungen_ohne_preise_returns_every_valuation_figure_as_null(client, engine):
    dealership_id = _betrieb(client, engine)
    manager = _manager(engine, dealership_id)
    seller = _headers(engine, dealership_id, AU)  # the auditor: reads Bewertungen, writes none of it
    created = client.post(
        "/v1/valuations",
        json={
            "vin": unique_vin(),
            "vehicleMake": "VW",
            "vehicleModel": "Golf",
            "finalOffer": "12000.00",
            "source": "manual",
        },
        headers=_headers(engine, dealership_id, I),
    )
    assert created.status_code == 201, created.text
    valuation_id = created.json()["id"]

    assert (
        _set(client, dealership_id, manager, "auditor", "valuations", may_read=True, with_prices=False).status_code
        == 200
    )
    # Bewertungen «ohne Preise» alone: the valuation is Bestand's and Verkauf's too, read with
    # prices, so it stays (the looser setting decides, Q2).
    assert client.get(f"/v1/valuations/{valuation_id}", headers=seller).json()["finalOffer"] == "12000.00"
    for module in ("stock", "sales"):
        assert _set(client, dealership_id, manager, "auditor", module, may_read=True, with_prices=False).status_code == 200
    read = client.get(f"/v1/valuations/{valuation_id}", headers=seller)
    assert read.status_code == 200, read.text
    assert read.json()["finalOffer"] is None
    assert read.json()["vehicleMake"] == "VW"
    listed = client.get("/v1/valuations?limit=50", headers=seller).json()["items"]
    assert [v["finalOffer"] for v in listed if v["id"] == valuation_id] == [None]
    assert client.get(f"/v1/valuations/{valuation_id}", headers=manager).json()["finalOffer"] == "12000.00"


def test_verkauf_ohne_preise_returns_the_margin_as_null_and_the_customers_prices_and_discount_as_they_are(
    client, engine
):
    from tests.identity_support import create_dealership, create_user
    from tests.platform.test_user_deactivation import _as, _offer_for

    dealership_id = create_dealership(client)
    seller = create_user(client, dealership_id, firstName="Sara", lastName="Seller")
    offer = _offer_for(client, seller)
    patched = client.patch(
        f"/v1/sales/offers/{offer['id']}",
        json={
            "vehicleSource": "manual",
            "vehicleLabel": "Škoda Octavia",
            "manualBasePrice": "30000.00",
            "discountType": "amount",
            "discountValue": "1500.00",
        },
        headers={**_as(seller), "If-Match": str(offer["version"])},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["discountAmount"] == "1500.00"

    manager = _manager(engine, dealership_id)
    reader = _headers(engine, dealership_id, AU)
    assert _set(client, dealership_id, manager, "auditor", "sales", may_read=True, with_prices=False).status_code == 200
    # The margin is Bestand's too (Q2): withheld only with Bestand «ohne Preise» as well.
    assert _set(client, dealership_id, manager, "auditor", "stock", may_read=True, with_prices=False).status_code == 200

    body = client.get(f"/v1/sales/offers/{offer['id']}", headers=reader)
    assert body.status_code == 200, body.text
    read = body.json()
    assert (read["margin"], read["costBasis"]) == (None, None)
    # What stands on the customer's offer stays (Q3 A): the price, the totals and the discount.
    assert (read["discountValue"], read["discountAmount"]) == ("1500.00", "1500.00")
    assert read["grossPrice"] == patched.json()["grossPrice"] and read["grossPrice"] is not None
    assert read["discountType"] == "amount"
    # The seller reads Verkauf with prices (the setting is the inventory role's).
    assert client.get(f"/v1/sales/offers/{offer['id']}", headers=_as(seller)).json()["discountAmount"] == "1500.00"

    # The versions keep the build-up as an untyped block: its figures are withheld by key
    # (the review of 2026-12-15, F1), its customer prices are not.
    document = client.post(f"/v1/sales/offers/{offer['id']}/documents", headers=_as(seller))
    assert document.status_code == 201, document.text
    versions = client.get(f"/v1/sales/offers/{offer['id']}/versions", headers=reader)
    assert versions.status_code == 200, versions.text
    pricing = versions.json()["items"][0]["pricing"]
    assert (pricing["margin"], pricing["costBasis"]) == (None, None)
    assert pricing["discountAmount"] == "1500.00"
    assert pricing["grossPrice"] == read["grossPrice"]
    seen = client.get(f"/v1/sales/offers/{offer['id']}/versions", headers=_as(seller)).json()["items"][0]["pricing"]
    assert seen["discountAmount"] == "1500.00"


def test_a_role_that_writes_the_module_cannot_be_set_to_read_it_without_prices(client, engine):
    """The review of 2026-12-15 (F2): a writer gets the figures as null and would send them back on
    its next save, erasing them. Anto, 24.12.2026 (Q1 A): who works in a module reads it with
    prices — the cell is refused for a role that writes a row of the module; «mit Preisen» and «no
    read» stay as they were."""

    dealership_id = _betrieb(client, engine)
    manager = _manager(engine, dealership_id)
    for role, module in (("sales", "sales"), ("inventory", "stock"), ("sales", "valuations"), ("parts", "workshop")):
        refused = _set(client, dealership_id, manager, role, module, may_read=True, with_prices=False)
        assert refused.status_code == 422, (role, module, refused.text)
        assert refused.json()["error"]["details"]["reason"] == "read_without_prices_writer"
    assert _set(client, dealership_id, manager, "sales", "stock", may_read=False, with_prices=False).status_code == 200
    assert (
        _set(client, dealership_id, manager, "technician", "stock", may_read=True, with_prices=False).status_code == 200
    )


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
                session,
                tenant_id=tenant,
                stock_item_id=item.id,
                valuation_id=uuid.uuid4(),
                amount=Decimal("15000.00"),
                valued_at=dt.datetime.now(dt.UTC),
                source="manual",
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


# --- the list query: a withheld figure neither sorts nor filters (the review of 2026-12-15, F-A) -----


def _registries():
    from app.inventory.services.stock_grid import STOCK_ITEM_COLUMNS
    from app.sales.services.deal_grid import DEAL_COLUMNS
    from app.valuation.services.valuation_grid import VALUATION_COLUMNS

    return {"StockItemRead": STOCK_ITEM_COLUMNS, "ValuationRead": VALUATION_COLUMNS, "DealRead": DEAL_COLUMNS}


def test_every_grid_column_of_a_marked_field_carries_the_fields_mark():
    """A sort, a bracketing filter and the cursor's sorted value give back what the row withholds,
    so a column of a marked response field carries the same mark — and no other column does."""

    import gc

    from pydantic.alias_generators import to_camel

    from app.core.list_query import ColumnSpec
    from app.inventory.schemas.stock_item import StockItemRead
    from app.main import app  # noqa: F401  (every registry imported)
    from app.sales.schemas.deal import DealRead
    from app.valuation.schemas.valuation import ValuationRead

    reads = {"StockItemRead": StockItemRead, "ValuationRead": ValuationRead, "DealRead": DealRead}
    for read_name, registry in _registries().items():
        fields = {to_camel(name): info for name, info in reads[read_name].model_fields.items()}
        for spec in registry:
            info = fields.get(spec.api_name)
            mark = private_figure_of(info.metadata) if info is not None else None
            assert spec.figure == mark, (read_name, spec.api_name, spec.figure, mark)
    # Every other registry: a money column whose name says it is a private figure carries a mark.
    for spec in (o for o in gc.get_objects() if isinstance(o, ColumnSpec)):
        snake = re.sub(r"(?<!^)(?=[A-Z])", "_", spec.api_name).lower()
        public = any(name.endswith(f".{snake}") for name in PUBLIC)
        if spec.value_type == "money" and _FIGURE_NAME.search(snake) and not public:
            assert spec.figure is not None, spec.api_name


def test_a_withheld_figure_neither_sorts_nor_filters_and_the_cursor_never_carries_it(client, engine):
    dealership_id = _betrieb(client, engine)
    manager = _manager(engine, dealership_id)
    _stock_car(engine, dealership_id)
    reader = _headers(engine, dealership_id, AU)
    assert _set(client, dealership_id, manager, "auditor", "stock", may_read=True, with_prices=False).status_code == 200

    for query in ("filter=purchasePrice:atLeast:19500", "sort=purchasePrice:asc&limit=1",
                  "sort=notionalInputTaxAmount:desc"):
        refused = client.get(f"/v1/inventory/stock-items?{query}", headers=reader)
        assert refused.status_code == 422, (query, refused.text)
        assert refused.json()["error"]["details"]["reason"] == "field_withheld", query
    # The grid's schema offers what the list takes: neither a sort nor a filter on a withheld column,
    # so a header or a saved view never asks for what is refused (the review of 2026-12-15).
    fields = {f["field"]: f for f in client.get("/v1/inventory/stock-items/grid-schema", headers=reader).json()["fields"]}
    assert (fields["purchasePrice"]["sortable"], fields["purchasePrice"]["operators"]) == (False, [])
    # PR-4: and it names the column as withheld, so the grid leaves it out. The margin is Verkauf's
    # too, read with prices here (Q2), so its column stays.
    assert {name for name, f in fields.items() if f["withheld"]} == {"purchasePrice", "notionalInputTaxAmount"}
    assert fields["listPrice"]["sortable"] is True and fields["listPrice"]["operators"]
    manager_fields = client.get("/v1/inventory/stock-items/grid-schema", headers=manager).json()["fields"]
    assert next(f for f in manager_fields if f["field"] == "purchasePrice")["sortable"] is True
    assert not any(f["withheld"] for f in manager_fields)
    # The valuation is Verkauf's and Bewertungen's too, read with prices: it sorts and filters (Q2).
    assert client.get("/v1/inventory/stock-items?filter=valuationRefAmount:atLeast:1", headers=reader).status_code == 200
    # Its public neighbours still sort and filter.
    assert client.get("/v1/inventory/stock-items?sort=listPrice:asc&filter=listPrice:atLeast:1", headers=reader).status_code == 200
    # With prices — the manager, or the cell back — they sort and filter as before.
    assert client.get("/v1/inventory/stock-items?filter=purchasePrice:atLeast:19500", headers=manager).json()["items"]
    _set(client, dealership_id, manager, "auditor", "stock", may_read=True, with_prices=True)
    assert client.get("/v1/inventory/stock-items?sort=purchasePrice:asc&limit=1", headers=reader).status_code == 200

    # Bewertungen: the same for the final offer, once every module naming it is «ohne Preise».
    for module in ("stock", "sales", "valuations"):
        assert _set(client, dealership_id, manager, "auditor", module, may_read=True, with_prices=False).status_code == 200
    assert client.get("/v1/inventory/stock-items?filter=valuationRefAmount:atLeast:1", headers=reader).status_code == 422
    for query in ("sort=finalOffer:asc&limit=1", "filter=finalOffer:atLeast:12500", "filter=providerValue:atMost:1"):
        refused = client.get(f"/v1/valuations?{query}", headers=reader)
        assert refused.status_code == 422, (query, refused.text)
        assert refused.json()["error"]["details"]["reason"] == "field_withheld", query

    # Verkauf (KAN-461 PR-4c): the deal's margin (Bestand and Verkauf «ohne Preise»), on the Sales
    # list and in its schema.
    # KAN-1376: the agreed deposit is a figure of Verkauf, withheld with it.
    for query in (
        "sort=margin:asc&limit=1", "filter=margin:atLeast:1", "filter=margin:lessThan:0",
        "sort=depositAmount:asc", "filter=depositAmount:atLeast:1",
    ):
        refused = client.get(f"/v1/sales/deals?{query}", headers=reader)
        assert refused.status_code == 422, (query, refused.text)
        assert refused.json()["error"]["details"]["reason"] == "field_withheld", query
    deal_fields = {f["field"]: f for f in client.get("/v1/sales/deals/grid-schema", headers=reader).json()["fields"]}
    assert (deal_fields["margin"]["sortable"], deal_fields["margin"]["operators"]) == (False, [])
    assert {name for name, f in deal_fields.items() if f["withheld"]} == {"margin", "depositAmount"}
    assert deal_fields["grossPrice"]["sortable"] is True and deal_fields["grossPrice"]["operators"]
    assert client.get("/v1/sales/deals?sort=grossPrice:asc&filter=grossPrice:atLeast:1", headers=reader).status_code == 200
    assert client.get("/v1/sales/deals?sort=margin:asc&filter=margin:atLeast:1", headers=manager).status_code == 200


def test_a_version_frozen_before_kan920_withholds_its_landed_cost_too():
    from app.sales.schemas.version import VersionRead

    keys = private_keys_of(VersionRead.model_fields["vehicle_snapshot"].metadata).keys
    assert {"purchasePrice", "landedCost", "landedCostTotal", "notionalInputTaxAmount"} <= set(keys)


def test_one_fact_carries_one_mark_on_the_stock_car_and_in_the_versions_snapshot():
    """The re-review of 2026-12-25: under the looser setting a wider mark is a looser one, so the car's
    purchase price frozen into an offer's or a contract's version must carry the stock read's mark —
    else a reader of Bestand «ohne Preise» and Verkauf «mit Preisen» got it null on the car and in clear
    through `/versions`."""

    from app.inventory.schemas.stock_item import StockItemRead
    from app.sales.schemas.version import VersionRead

    snapshot = private_keys_of(VersionRead.model_fields["vehicle_snapshot"].metadata).keys
    stock_read = {
        "purchasePrice": private_figure_of(StockItemRead.model_fields["purchase_price"].metadata),
        "notionalInputTaxAmount": private_figure_of(StockItemRead.model_fields["notional_input_tax_amount"].metadata),
    }
    for key, mark in stock_read.items():
        assert mark is not None and snapshot[key] == mark, key
    for key in ("landedCostTotal", "landedCost"):
        assert snapshot[key] == STOCK_FIGURE, key

    token = withholding({"stock", "workshop"})  # Bestand «ohne Preise», Verkauf «mit Preisen»
    try:
        assert all(snapshot[key].hidden() for key in ("purchasePrice", "landedCostTotal", "landedCost", "notionalInputTaxAmount"))
        assert stock_read["purchasePrice"].hidden()
    finally:
        reset_withheld(token)
    token = withholding({"sales", "workshop"})  # Verkauf «ohne Preise», Bestand «mit Preisen»
    try:
        assert not snapshot["purchasePrice"].hidden() and not stock_read["purchasePrice"].hidden()
    finally:
        reset_withheld(token)
