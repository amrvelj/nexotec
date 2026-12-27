"""KAN-1265 PR 4, the formula as KAN-1327 rules it (Anto, 24.12.2026; ADR-291 (8)): the stock
read's cost basis and margin, and the price card's margin preview. Over HTTP, on Postgres.

- Cost basis = what was paid, VAT included: the purchase price, with its VAT at the Betrieb's rate
  where the supplier charges it, + every Wagenbuch `landed_cost` line; the fiktiver Vorsteuerabzug
  does not lower it. None for a car not bought or stornoed, nor for a VAT-charging supplier's car
  while no rate is set.
- Margin = the sale price incl. MWST − the cost basis, in percent of that price.
- Both private figures (`MARGIN_FIGURE`): null for a reader of Bestand or Verkauf «ohne Preise».
- The preview `GET …/margin?price=` answers the same figures for a typed price: 422 for a price at
  or below zero, 404 for another Betrieb's car.
"""

from __future__ import annotations

import datetime as dt
import re
import uuid
from decimal import Decimal

from sqlalchemy import event
from sqlalchemy.orm import sessionmaker

from app.core.auth import AccessRole
from app.core.permissions import (
    CONFIGURABLE_READ_ROLES,
    MARGIN_FIGURE,
    ReadModule,
    ReadSetting,
    modules_without_prices,
    readable_modules,
)
from app.inventory.models.stock_item import StockItem, StockItemCondition
from app.inventory.models.stock_item_ledger import LedgerCategory
from app.inventory.schemas.purchase import PurchaseStornoRequest, RecordPurchaseRequest
from app.inventory.schemas.stock_item import StockItemCreate
from app.inventory.services.ledger import record_cost
from app.inventory.services.margin import cost_basis, margin_at
from app.inventory.services.purchase import record_purchase, storno_purchase
from app.inventory.services.stock_item import create_stock_item
from app.platform.organisation.models.dealership import Dealership
from tests.platform.test_kan872_role_read_access import _betrieb, _headers, _manager, _set
from tests.stock_support import supplier_contact
from tests.vin_support import unique_vin

I, F = AccessRole.INVENTORY, AccessRole.FINANCE


def _session(engine):
    return sessionmaker(bind=engine, expire_on_commit=False)()


def _set_vat_rate(engine, dealership_id: str, rate: Decimal | None) -> None:
    session = _session(engine)
    try:
        session.get(Dealership, uuid.UUID(dealership_id)).vat_rate = rate
        session.commit()
    finally:
        session.close()


def _car(
    engine,
    dealership_id: str,
    *,
    purchase_price: str | None = "20000.00",
    vat_registered_supplier: bool = False,
    additional_costs: str | None = None,
    sale_price: str | None = "25000.00",
) -> str:
    """A used car, bought (unless `purchase_price` is None) from a private seller or a
    VAT-registered business, with its sale price."""

    session = _session(engine)
    try:
        tenant_id = uuid.UUID(dealership_id)
        item = create_stock_item(
            session,
            tenant_id=tenant_id,
            data=StockItemCreate(vehicle_label="Škoda Octavia", condition=StockItemCondition.USED, vin=unique_vin()),
            actor_id=uuid.uuid4(),
        )
        if purchase_price is not None:
            item = record_purchase(
                session,
                item=item,
                data=RecordPurchaseRequest(
                    supplier_contact_id=supplier_contact(
                        session,
                        tenant_id=tenant_id,
                        name="Auto Grossist AG" if vat_registered_supplier else "Hans Muster",
                        business=vat_registered_supplier,
                        vat_registered=vat_registered_supplier,
                    ),
                    odometer_km=42_000,
                    key_count=2,
                    supplier_is_vat_registered=vat_registered_supplier,
                    purchase_price=Decimal(purchase_price),
                    purchase_date=dt.date(2026, 12, 1),
                    additional_costs=Decimal(additional_costs) if additional_costs is not None else None,
                ),
                actor_id=uuid.uuid4(),
            )
        item = session.get(StockItem, item.id)
        item.effective_price = Decimal(sale_price) if sale_price is not None else None
        session.commit()
        return str(item.id)
    finally:
        session.close()


def _book_landed_cost(engine, item_id: str, amount: str) -> None:
    session = _session(engine)
    try:
        record_cost(
            session,
            item=session.get(StockItem, uuid.UUID(item_id)),
            category=LedgerCategory.LANDED_COST,
            amount=Decimal(amount),
            occurred_at=dt.datetime.now(dt.UTC),
            source_ref=f"test:{uuid.uuid4()}",
            actor_id=None,
        )
        session.commit()
    finally:
        session.close()


def _read(client, headers, item_id: str) -> dict:
    response = client.get(f"/v1/inventory/stock-items/{item_id}", headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()
    return {key: body[key] for key in ("costBasis", "margin", "marginPercent")}


def _preview(client, headers, item_id: str, price: str):
    return client.get(f"/v1/inventory/stock-items/{item_id}/margin", params={"price": price}, headers=headers)


def test_a_private_sellers_car_the_margin_is_the_price_minus_what_was_paid(client, engine):
    """Bought for CHF 20,000 from a private seller, sold for CHF 25,000 incl. MWST: CHF 5,000. The
    fiktiver Vorsteuerabzug (1,498.61) stays a fact of the purchase and does not count."""

    dealership_id = _betrieb(client, engine)
    _set_vat_rate(engine, dealership_id, Decimal("8.10"))
    item_id = _car(engine, dealership_id)

    assert _read(client, _headers(engine, dealership_id, I), item_id) == {
        "costBasis": "20000.00",
        "margin": "5000.00",
        "marginPercent": "20.0",
    }
    car = client.get(f"/v1/inventory/stock-items/{item_id}", headers=_headers(engine, dealership_id, I)).json()
    assert car["notionalInputTaxAmount"] == "1498.61"


def test_a_vat_charging_suppliers_price_counts_with_its_vat_and_landed_costs_as_booked(client, engine):
    dealership_id = _betrieb(client, engine)
    _set_vat_rate(engine, dealership_id, Decimal("8.10"))
    item_id = _car(engine, dealership_id, vat_registered_supplier=True, additional_costs="300.00")
    _book_landed_cost(engine, item_id, "200.00")  # booked by hand

    read = _read(client, _headers(engine, dealership_id, I), item_id)
    # 20,000 × 1.081 = 21,620, + 300 + 200; 25,000 − 22,120 = 2,880, 11.52 % of 25,000.
    assert read == {"costBasis": "22120.00", "margin": "2880.00", "marginPercent": "11.5"}


def test_a_sale_below_the_cost_basis_is_a_negative_margin(client, engine):
    dealership_id = _betrieb(client, engine)
    _set_vat_rate(engine, dealership_id, Decimal("8.10"))
    item_id = _car(engine, dealership_id, vat_registered_supplier=True, sale_price="20000.00")

    assert _read(client, _headers(engine, dealership_id, I), item_id) == {
        "costBasis": "21620.00",
        "margin": "-1620.00",
        "marginPercent": "-8.1",
    }


def test_a_car_not_bought_or_stornoed_has_no_cost_basis(client, engine):
    dealership_id = _betrieb(client, engine)
    _set_vat_rate(engine, dealership_id, Decimal("8.10"))
    headers = _headers(engine, dealership_id, I)
    never = _car(engine, dealership_id, purchase_price=None)
    assert _read(client, headers, never) == {"costBasis": None, "margin": None, "marginPercent": None}

    stornoed = _car(engine, dealership_id, additional_costs="300.00")
    _book_landed_cost(engine, stornoed, "200.00")  # stays after the storno: paid whatever happens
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
    assert _read(client, headers, stornoed) == {"costBasis": None, "margin": None, "marginPercent": None}


def test_without_a_sale_price_the_cost_basis_shows_and_the_margin_does_not(client, engine):
    dealership_id = _betrieb(client, engine)
    _set_vat_rate(engine, dealership_id, Decimal("8.10"))
    headers = _headers(engine, dealership_id, I)
    unpriced = _car(engine, dealership_id, vat_registered_supplier=True, sale_price=None)
    assert _read(client, headers, unpriced) == {"costBasis": "21620.00", "margin": None, "marginPercent": None}


def test_without_a_vat_rate_only_a_vat_charging_suppliers_car_has_no_cost_basis(client, engine):
    """Never a guessed rate, and never a basis that leaves the VAT out; a car paid for without VAT
    needs no rate. Since KAN-1693 a purchase is refused without a rate, so the rate is cleared after the
    bookings (it can be cleared again; a Betrieb may have traded before it had one)."""

    dealership_id = _betrieb(client, engine)
    _set_vat_rate(engine, dealership_id, Decimal("8.10"))
    headers = _headers(engine, dealership_id, I)
    business = _car(engine, dealership_id, vat_registered_supplier=True)
    private = _car(engine, dealership_id)
    _set_vat_rate(engine, dealership_id, None)
    unknown = {"costBasis": None, "margin": None, "marginPercent": None}
    assert _read(client, headers, business) == unknown
    preview = _preview(client, headers, business, "25000.00")
    assert preview.status_code == 200, preview.text
    assert preview.json() == unknown
    assert _read(client, headers, private) == {"costBasis": "20000.00", "margin": "5000.00", "marginPercent": "20.0"}


def test_the_list_carries_each_cars_figures(client, engine):
    dealership_id = _betrieb(client, engine)
    _set_vat_rate(engine, dealership_id, Decimal("8.10"))
    private = _car(engine, dealership_id)
    business = _car(engine, dealership_id, vat_registered_supplier=True, additional_costs="300.00")
    never = _car(engine, dealership_id, purchase_price=None)

    listed = client.get("/v1/inventory/stock-items?limit=50", headers=_headers(engine, dealership_id, I))
    assert listed.status_code == 200, listed.text
    by_id = {row["id"]: (row["costBasis"], row["margin"]) for row in listed.json()["items"]}
    assert by_id[private] == ("20000.00", "5000.00")
    assert by_id[business] == ("21920.00", "3080.00")
    assert by_id[never] == (None, None)


def test_the_preview_answers_the_margin_at_a_typed_price(client, engine):
    dealership_id = _betrieb(client, engine)
    _set_vat_rate(engine, dealership_id, Decimal("8.10"))
    headers = _headers(engine, dealership_id, I)
    item_id = _car(engine, dealership_id)

    response = _preview(client, headers, item_id, "31900.00")
    assert response.status_code == 200, response.text
    assert response.json() == {"costBasis": "20000.00", "margin": "11900.00", "marginPercent": "37.3"}
    # The sale price on the car is unchanged: the preview writes nothing.
    assert _read(client, headers, item_id)["margin"] == "5000.00"

    not_bought = _car(engine, dealership_id, purchase_price=None)
    assert _preview(client, headers, not_bought, "31900.00").json() == {
        "costBasis": None,
        "margin": None,
        "marginPercent": None,
    }


def test_the_preview_refuses_a_price_that_is_not_a_positive_amount(client, engine):
    dealership_id = _betrieb(client, engine)
    _set_vat_rate(engine, dealership_id, Decimal("8.10"))
    headers = _headers(engine, dealership_id, I)
    item_id = _car(engine, dealership_id)

    for price in ("0", "-100.00", "abc", "100.001", "NaN"):
        assert _preview(client, headers, item_id, price).status_code == 422, price
    missing = client.get(f"/v1/inventory/stock-items/{item_id}/margin", headers=headers)
    assert missing.status_code == 422, missing.text


def test_another_betriebs_car_is_404_to_the_preview(client, engine):
    ours = _betrieb(client, engine, name="Garage Eigen AG")
    theirs = _betrieb(client, engine, name="Garage Fremd AG")
    _set_vat_rate(engine, theirs, Decimal("8.10"))
    their_car = _car(engine, theirs)

    response = _preview(client, _headers(engine, ours, I), their_car, "25000.00")
    assert response.status_code == 404, response.text
    assert _preview(client, _headers(engine, ours, I), str(uuid.uuid4()), "25000.00").status_code == 404


def test_a_reader_of_bestand_and_verkauf_ohne_preise_gets_neither_figure(client, engine):
    """`MARGIN_FIGURE` is Bestand's and Verkauf's: the looser setting decides (KAN-872 Q2, Anto
    24.12.2026) — one of them read with prices shows both figures; both «ohne Preise» withhold them."""

    dealership_id = _betrieb(client, engine)
    _set_vat_rate(engine, dealership_id, Decimal("8.10"))
    manager = _manager(engine, dealership_id)
    item_id = _car(engine, dealership_id)
    reader = _headers(engine, dealership_id, AccessRole.AUDITOR)  # the auditor: reads Bestand and Verkauf, writes none of them
    withheld = {"costBasis": None, "margin": None, "marginPercent": None}

    assert _read(client, reader, item_id)["margin"] == "5000.00"

    for module in ("stock", "sales"):  # one alone: both figures stay
        stored = _set(client, dealership_id, manager, "auditor", module, may_read=True, with_prices=False)
        assert stored.status_code == 200, stored.text
        assert _read(client, reader, item_id)["margin"] == "5000.00", module
        _set(client, dealership_id, manager, "auditor", module, may_read=True, with_prices=True)

    for module in ("stock", "sales"):
        assert _set(client, dealership_id, manager, "auditor", module, may_read=True, with_prices=False).status_code == 200
    assert _read(client, reader, item_id) == withheld
    preview = _preview(client, reader, item_id, "31900.00")
    assert preview.status_code == 200, preview.text
    assert preview.json() == withheld
    listed = client.get("/v1/inventory/stock-items?limit=50", headers=reader).json()["items"]
    assert [row["margin"] for row in listed if row["id"] == item_id] == [None]

    # Verkauf «ohne Preise» alone keeps Bestand's own purchase price and the margin's figures.
    _set(client, dealership_id, manager, "auditor", "stock", may_read=True, with_prices=True)
    body = client.get(f"/v1/inventory/stock-items/{item_id}", headers=reader).json()
    assert body["purchasePrice"] == "20000.00" and body["costBasis"] == "20000.00"
    # The manager always sees them.
    assert _read(client, manager, item_id)["costBasis"] == "20000.00"


def test_the_formula_rounds_the_purchases_vat_to_the_rappen_and_the_percent_to_one_decimal():
    """The VAT of a purchase kept without it is added once, to the Rappen (half away from zero); the
    percent of the sale price rounds the same way to one decimal."""

    # 9,999.95 × 1.081 = 10,809.94595.
    basis = cost_basis(
        purchase_price=Decimal("9999.95"),
        supplier_charges_vat=True,
        landed_cost_total=Decimal("0.05"),
        vat_rate=Decimal("8.10"),
    )
    assert basis == Decimal("10810.00")
    # Half a Rappen rounds up: 0.50 × 1.05 = 0.525.
    half = cost_basis(
        purchase_price=Decimal("0.50"), supplier_charges_vat=True, landed_cost_total=Decimal(0), vat_rate=Decimal("5.00")
    )
    assert half == Decimal("0.53")
    # Whether the supplier charges VAT was not recorded: the price counts as paid.
    unknown = cost_basis(
        purchase_price=Decimal("100.00"), supplier_charges_vat=None, landed_cost_total=Decimal(0), vat_rate=None
    )
    assert unknown == Decimal("100.00")
    # A half step rounds away from zero: 0.65 on 100.00 is 0.65 %, shown 0.7 % (and −0.7 %).
    for paid, percent in (("99.35", "0.7"), ("100.65", "-0.7")):
        assert margin_at(price=Decimal("100.00"), basis=Decimal(paid)).margin_percent == Decimal(percent), paid
    assert margin_at(price=Decimal("25000.00"), basis=None).margin is None
    assert margin_at(price=None, basis=Decimal("1.00")).cost_basis == Decimal("1.00")


def test_a_page_of_bought_cars_reads_the_landed_costs_and_the_betrieb_once(client, engine):
    """One query for the page's landed costs and one read of the Betrieb, however many cars are
    bought: five cost the cost basis and margin what one does."""

    dealership_id = _betrieb(client, engine)
    _set_vat_rate(engine, dealership_id, Decimal("8.10"))
    headers = _headers(engine, dealership_id, I)
    ledger = re.compile(r"\bFROM stock_item_ledger\b")
    betrieb = re.compile(r"\bFROM dealership\b(?!_)")

    def _counted() -> tuple[int, int, list[str]]:
        statements: list[str] = []

        def _record(_conn, _cursor, statement, *_args):
            statements.append(statement)

        event.listen(engine, "before_cursor_execute", _record)
        try:
            listed = client.get("/v1/inventory/stock-items?limit=50", headers=headers)
        finally:
            event.remove(engine, "before_cursor_execute", _record)
        assert listed.status_code == 200, listed.text
        margins = [row["margin"] for row in listed.json()["items"]]
        return sum(bool(ledger.search(s)) for s in statements), sum(bool(betrieb.search(s)) for s in statements), margins

    _car(engine, dealership_id, vat_registered_supplier=True)
    one_ledger, one_betrieb, margins = _counted()
    assert margins == ["3380.00"]
    for _ in range(4):
        _car(engine, dealership_id, vat_registered_supplier=True)
    five_ledger, five_betrieb, margins = _counted()
    assert margins == ["3380.00"] * 5

    assert one_ledger == five_ledger == 1, "the page's landed costs in one query"
    assert five_betrieb == one_betrieb, "one read of the Betrieb for the page, not one per car"


def test_the_sessions_price_flags_agree_with_what_the_server_withholds_for_the_margin():
    """The car page draws the cost basis and margin rows only for a session reading Bestand and
    Verkauf «mit Preisen» (`readableModules`); the server withholds them by `MARGIN_FIGURE`. The two
    rules agree for every role, the manager and platform staff, with and without a setting."""

    margin_modules = {ReadModule.STOCK, ReadModule.SALES}
    assert {m.value for m in margin_modules} == set(MARGIN_FIGURE.modules)
    without = ReadSetting(may_read=True, with_prices=False)
    closed = ReadSetting(may_read=False, with_prices=False)
    cases = [(frozenset({AccessRole.PLATFORM_ADMIN}), False, {}), (frozenset({AccessRole.SALES}), True, {})]
    for role in CONFIGURABLE_READ_ROLES:
        cases.append((frozenset({role}), False, {}))
        for module in margin_modules:
            for cell in (without, closed):
                cases.append((frozenset({role}), False, {(role, module): cell}))
                cases.append((frozenset({role}), True, {(role, module): cell}))
    for roles, manager, settings in cases:
        session = readable_modules(roles=roles, is_dealer_manager=manager, settings=settings)
        drawn = all(session.get(module) is True for module in margin_modules)
        withheld = bool(modules_without_prices(roles=roles, is_dealer_manager=manager, settings=settings) & margin_modules)
        assert drawn is not withheld, (roles, manager, settings)
    # The manager and staff read every module with prices: their rows are always drawn.
    for roles, manager in ((frozenset({AccessRole.PLATFORM_ADMIN}), False), (frozenset({AccessRole.SALES}), True)):
        assert readable_modules(roles=roles, is_dealer_manager=manager) == dict.fromkeys(ReadModule, True)
