"""KAN-1265 PR 4 (ADR-254, ADR-291 (1), (2), (4); Anto, 22.12.2026: the car page shows the margin
without VAT): the stock read's cost basis and margin, and the price card's margin preview. Over
HTTP, on Postgres.

- Cost basis = Einstandspreis + every Wagenbuch `landed_cost` line − the fiktiver Vorsteuerabzug;
  none for a car not bought or stornoed.
- Margin = the sale price without VAT at the Betrieb's rate − the cost basis; none without a rate.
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
from app.inventory.services.margin import margin_at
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


def test_adr_291s_example_a_private_sellers_car_sold_for_25000(client, engine):
    """ADR-291: bought for CHF 20,000 from a private seller (notional credit 20,000 × 8.1/108.1 =
    1,498.61), sold for CHF 25,000 incl. 8.1 % VAT (23,126.73 without): margin CHF 4,625.34."""

    dealership_id = _betrieb(client, engine)
    _set_vat_rate(engine, dealership_id, Decimal("8.10"))
    item_id = _car(engine, dealership_id)

    assert _read(client, _headers(engine, dealership_id, I), item_id) == {
        "costBasis": "18501.39",
        "margin": "4625.34",
        "marginPercent": "20.0",
    }


def test_a_vat_registered_suppliers_car_has_no_notional_credit_and_landed_costs_count(client, engine):
    dealership_id = _betrieb(client, engine)
    _set_vat_rate(engine, dealership_id, Decimal("8.10"))
    item_id = _car(engine, dealership_id, vat_registered_supplier=True, additional_costs="300.00")
    _book_landed_cost(engine, item_id, "200.00")  # booked by hand

    read = _read(client, _headers(engine, dealership_id, I), item_id)
    # 20,000 + 300 + 200; 23,126.73 − 20,500.00 = 2,626.73, 11.4 % of the price without VAT.
    assert read == {"costBasis": "20500.00", "margin": "2626.73", "marginPercent": "11.4"}


def test_a_sale_below_the_cost_basis_is_a_negative_margin(client, engine):
    dealership_id = _betrieb(client, engine)
    _set_vat_rate(engine, dealership_id, Decimal("8.10"))
    item_id = _car(engine, dealership_id, vat_registered_supplier=True, sale_price="20000.00")

    # 20,000 incl. 8.1 % is 18,501.39 without; less the 20,000 cost basis.
    assert _read(client, _headers(engine, dealership_id, I), item_id) == {
        "costBasis": "20000.00",
        "margin": "-1498.61",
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


def test_without_a_sale_price_or_a_vat_rate_the_cost_basis_shows_and_the_margin_does_not(client, engine):
    dealership_id = _betrieb(client, engine)
    _set_vat_rate(engine, dealership_id, Decimal("8.10"))
    headers = _headers(engine, dealership_id, I)
    unpriced = _car(engine, dealership_id, vat_registered_supplier=True, sale_price=None)
    assert _read(client, headers, unpriced) == {"costBasis": "20000.00", "margin": None, "marginPercent": None}

    priced = _car(engine, dealership_id, vat_registered_supplier=True)
    _set_vat_rate(engine, dealership_id, None)  # never a guessed rate
    assert _read(client, headers, priced) == {"costBasis": "20000.00", "margin": None, "marginPercent": None}
    preview = _preview(client, headers, priced, "25000.00")
    assert preview.status_code == 200, preview.text
    assert preview.json() == {"costBasis": "20000.00", "margin": None, "marginPercent": None}


def test_the_list_carries_each_cars_figures(client, engine):
    dealership_id = _betrieb(client, engine)
    _set_vat_rate(engine, dealership_id, Decimal("8.10"))
    private = _car(engine, dealership_id)
    business = _car(engine, dealership_id, vat_registered_supplier=True, additional_costs="300.00")
    never = _car(engine, dealership_id, purchase_price=None)

    listed = client.get("/v1/inventory/stock-items?limit=50", headers=_headers(engine, dealership_id, I))
    assert listed.status_code == 200, listed.text
    by_id = {row["id"]: (row["costBasis"], row["margin"]) for row in listed.json()["items"]}
    assert by_id[private] == ("18501.39", "4625.34")
    assert by_id[business] == ("20300.00", "2826.73")
    assert by_id[never] == (None, None)


def test_the_preview_answers_the_margin_at_a_typed_price(client, engine):
    dealership_id = _betrieb(client, engine)
    _set_vat_rate(engine, dealership_id, Decimal("8.10"))
    headers = _headers(engine, dealership_id, I)
    item_id = _car(engine, dealership_id)

    response = _preview(client, headers, item_id, "31900.00")
    assert response.status_code == 200, response.text
    # 31,900 incl. 8.1 % is 29,509.71 without; less 18,501.39.
    assert response.json() == {"costBasis": "18501.39", "margin": "11008.32", "marginPercent": "37.3"}
    # The sale price on the car is unchanged: the preview writes nothing.
    assert _read(client, headers, item_id)["margin"] == "4625.34"

    not_bought = _car(engine, dealership_id, purchase_price=None)
    assert _preview(client, headers, not_bought, "31900.00").json() == {
        "costBasis": None,
        "margin": None,
        "marginPercent": None,
    }


def test_the_preview_refuses_a_price_that_is_not_a_positive_amount(client, engine):
    dealership_id = _betrieb(client, engine)
    headers = _headers(engine, dealership_id, I)
    item_id = _car(engine, dealership_id)

    for price in ("0", "-100.00", "abc", "100.001", "NaN"):
        assert _preview(client, headers, item_id, price).status_code == 422, price
    missing = client.get(f"/v1/inventory/stock-items/{item_id}/margin", headers=headers)
    assert missing.status_code == 422, missing.text


def test_another_betriebs_car_is_404_to_the_preview(client, engine):
    ours = _betrieb(client, engine, name="Garage Eigen AG")
    theirs = _betrieb(client, engine, name="Garage Fremd AG")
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

    assert _read(client, reader, item_id)["margin"] == "4625.34"

    for module in ("stock", "sales"):  # one alone: both figures stay
        stored = _set(client, dealership_id, manager, "auditor", module, may_read=True, with_prices=False)
        assert stored.status_code == 200, stored.text
        assert _read(client, reader, item_id)["margin"] == "4625.34", module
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
    assert body["purchasePrice"] == "20000.00" and body["costBasis"] == "18501.39"
    # The manager always sees them.
    assert _read(client, manager, item_id)["costBasis"] == "18501.39"


def test_the_margin_rounds_once_from_the_documents_price_without_vat():
    """The price without VAT is the gross price less the VAT the document prints for it
    (`included_vat`), so the car page and the paper agree to the Rappen; the percent rounds half
    away from zero to one decimal."""

    figures = margin_at(price=Decimal("19.95"), basis=Decimal("10.00"), vat_rate=Decimal("8.1"))
    # 19.95 incl. 8.1 % prints VAT 1.49, so 18.46 without; 8.46 / 18.46 = 45.829… %.
    assert (figures.margin, figures.margin_percent) == (Decimal("8.46"), Decimal("45.8"))
    # A half step rounds away from zero: 0.65 on 100.00 (at 0 %) is 0.65 %, shown 0.7 % (and −0.7 %).
    for basis, percent in (("99.35", "0.7"), ("100.65", "-0.7")):
        figures = margin_at(price=Decimal("100.00"), basis=Decimal(basis), vat_rate=Decimal(0))
        assert figures.margin_percent == Decimal(percent), basis
    assert margin_at(price=Decimal("25000.00"), basis=None, vat_rate=Decimal("8.1")).margin is None
    assert margin_at(price=None, basis=Decimal("1.00"), vat_rate=Decimal("8.1")).cost_basis == Decimal("1.00")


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

    _car(engine, dealership_id)
    one_ledger, one_betrieb, margins = _counted()
    assert margins == ["4625.34"]
    for _ in range(4):
        _car(engine, dealership_id)
    five_ledger, five_betrieb, margins = _counted()
    assert margins == ["4625.34"] * 5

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
