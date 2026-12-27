"""KAN-1322 (Anto, 22.12.2026, KAN-1205): «Marge» is a Stock grid column — the read's `margin`
(KAN-1327, `services/margin.py`), sorted and filtered server-side by the same figure worked out in
SQL, a private figure (`MARGIN_FIGURE`) a role reading Bestand or Verkauf «ohne Preise» can neither
see, sort nor filter (ADR-370) — and the key figures sum it, with its percent. Over HTTP, on Postgres.
"""

from __future__ import annotations

from decimal import Decimal
from fractions import Fraction

from app.core.auth import AccessRole
from app.core.money import round_to
from tests.inventory.test_kan1265_cost_basis_margin import _book_landed_cost, _car, _set_vat_rate
from tests.platform.test_kan872_role_read_access import _betrieb, _headers, _manager, _set

I, F = AccessRole.INVENTORY, AccessRole.FINANCE
LIST = "/v1/inventory/stock-items"
FIGURES = "/v1/inventory/stock-items/figures"
SCHEMA = "/v1/inventory/stock-items/grid-schema"


def _list(client, headers, **params) -> dict:
    response = client.get(LIST, headers=headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def _margins(client, headers, **params) -> list[tuple[str, str | None]]:
    return [(item["id"], item["margin"]) for item in _list(client, headers, **params)["items"]]


def _stock(client, engine):
    """A Betrieb at 8.1 % with cars whose margins differ in every part of the sum: a private
    seller's car, a VAT-registered supplier's with landed costs, one sold below
    its cost basis, odd Rappen prices, and two cars without a margin (not bought; no price)."""

    dealership_id = _betrieb(client, engine)
    _set_vat_rate(engine, dealership_id, Decimal("8.10"))
    cars = {
        "private": _car(engine, dealership_id),  # margin 5,000.00
        "landed": _car(engine, dealership_id, vat_registered_supplier=True, additional_costs="300.00"),
        "below": _car(engine, dealership_id, vat_registered_supplier=True, sale_price="20000.00"),
        "odd": _car(engine, dealership_id, purchase_price="12345.67", sale_price="17777.77"),
        "odd2": _car(engine, dealership_id, vat_registered_supplier=True, purchase_price="9999.99", sale_price="13333.33"),
        "unbought": _car(engine, dealership_id, purchase_price=None),
        "unpriced": _car(engine, dealership_id, sale_price=None),
    }
    _book_landed_cost(engine, cars["landed"], "200.00")
    _book_landed_cost(engine, cars["odd"], "0.03")
    return dealership_id, cars


def test_marge_is_a_money_column_of_the_schema_hidden_by_default(client, engine):
    dealership_id = _betrieb(client, engine)
    response = client.get(SCHEMA, headers=_headers(engine, dealership_id, I))
    assert response.status_code == 200, response.text
    field = next(f for f in response.json()["fields"] if f["field"] == "margin")
    assert field["type"] == "money" and field["sortable"] is True and field["defaultVisible"] is False
    assert field["labelKey"] == "stockList.columns.margin"
    assert "atLeast" in field["operators"] and "isEmpty" not in field["operators"]


def test_the_grids_margin_is_exactly_the_reads_margin(client, engine):
    """Every car found by «Marge ist gleich» its own read's margin: the SQL figure is the Python
    one to the Rappen, landed costs and the rounded VAT of the purchase included."""

    dealership_id, cars = _stock(client, engine)
    headers = _headers(engine, dealership_id, I)
    read = dict(_margins(client, headers, limit=50))
    assert read[cars["private"]] == "5000.00"
    assert read[cars["unbought"]] is None and read[cars["unpriced"]] is None
    for name in ("private", "landed", "below", "odd", "odd2"):
        found = _margins(client, headers, filter=f"margin:equals:{read[cars[name]]}")
        assert [car for car, _ in found] == [cars[name]], name


def test_marge_sorts_server_side_cars_without_one_last_and_pages_by_cursor(client, engine):
    dealership_id, cars = _stock(client, engine)
    headers = _headers(engine, dealership_id, I)
    read = dict(_margins(client, headers, limit=50))
    with_margin = sorted((car for car, margin in read.items() if margin is not None), key=lambda c: Decimal(read[c]))

    ascending = [car for car, _ in _margins(client, headers, sort="margin:asc,stockNumber:asc", limit=50)]
    assert ascending[:5] == with_margin and set(ascending[5:]) == {cars["unbought"], cars["unpriced"]}
    descending = [car for car, _ in _margins(client, headers, sort="margin:desc,stockNumber:asc", limit=50)]
    assert descending[:5] == list(reversed(with_margin))

    paged: list[str] = []
    cursor = None
    while True:
        params = {"sort": "margin:asc,stockNumber:asc", "limit": 2}
        if cursor:
            params["cursor"] = cursor
        page = _list(client, headers, **params)
        paged += [item["id"] for item in page["items"]]
        cursor = page["nextCursor"]
        if not cursor:
            break
    assert paged == ascending


def test_marge_filters_by_its_bounds(client, engine):
    dealership_id, cars = _stock(client, engine)
    headers = _headers(engine, dealership_id, I)
    below_zero = {car for car, _ in _margins(client, headers, filter="margin:lessThan:0")}
    assert below_zero == {cars["below"]}
    at_least = {car for car, _ in _margins(client, headers, filter="margin:atLeast:5000.00")}
    assert cars["private"] in at_least and cars["below"] not in at_least
    assert not at_least & {cars["unbought"], cars["unpriced"]}
    assert {car for car, _ in _margins(client, headers, filter="margin:greaterThan:5000.00")} == at_least - {
        cars["private"]
    }


PRICES = {"private": "25000.00", "landed": "25000.00", "below": "20000.00", "odd": "17777.77", "odd2": "13333.33"}


def test_the_key_figures_sum_the_margin_and_give_its_percent(client, engine):
    """The sum of the margins the rows show, and its percent of the same cars' sale prices
    (incl. MWST), to one decimal; the list's filters hold."""

    dealership_id, cars = _stock(client, engine)
    headers = _headers(engine, dealership_id, I)
    read = dict(_margins(client, headers, limit=50))

    def expected(names):
        total = sum(Decimal(read[cars[n]]) for n in names)
        prices = sum(Decimal(PRICES[n]) for n in names)
        return str(total), str(round_to(Fraction(total) / Fraction(prices) * 100, Decimal("0.1")).quantize(Decimal("0.1")))

    figures = client.get(FIGURES, headers=headers).json()
    assert (figures["margin"], figures["marginPercent"]) == expected(PRICES)

    narrowed = client.get(FIGURES, headers=headers, params={"filter": "margin:lessThan:0"}).json()
    assert (narrowed["margin"], narrowed["marginPercent"]) == expected(["below"]) == ("-1620.00", "-8.1")


def test_without_a_vat_rate_a_vat_charging_suppliers_car_has_no_margin_to_sort_filter_or_sum(client, engine):
    """Its price is kept without the VAT, and no rate is guessed; a private seller's car needs none. The
    rate is cleared after the bookings: since KAN-1693 a purchase is refused without one."""

    dealership_id = _betrieb(client, engine)
    _set_vat_rate(engine, dealership_id, Decimal("8.10"))
    private = _car(engine, dealership_id)
    business = _car(engine, dealership_id, vat_registered_supplier=True, sale_price="30000.00")
    _set_vat_rate(engine, dealership_id, None)
    headers = _headers(engine, dealership_id, I)

    assert _margins(client, headers, sort="margin:desc") == [(private, "5000.00"), (business, None)]
    assert _margins(client, headers, filter="margin:atLeast:0") == [(private, "5000.00")]
    figures = client.get(FIGURES, headers=headers).json()
    # The percent is of the counted car's price alone.
    assert (figures["margin"], figures["marginPercent"]) == ("5000.00", "20.0")


def test_marge_is_withheld_from_a_reader_of_bestand_and_verkauf_ohne_preise(client, engine):
    """ADR-370: null in the row and the figures, neither offered nor taken as a sort or a filter —
    a sort or a bracketing filter would give the figure back. `MARGIN_FIGURE` is Bestand's and
    Verkauf's, so it takes both «ohne Preise» (the looser setting decides, KAN-872 Q2)."""

    dealership_id, _cars = _stock(client, engine)
    reader = _headers(engine, dealership_id, AccessRole.AUDITOR)
    assert client.get(FIGURES, headers=reader).json()["margin"] is not None
    for module in ("stock", "sales"):
        stored = _set(client, dealership_id, _manager(engine, dealership_id), "auditor", module, may_read=True,
                      with_prices=False)
        assert stored.status_code == 200, stored.text

    field = next(f for f in client.get(SCHEMA, headers=reader).json()["fields"] if f["field"] == "margin")
    assert field["sortable"] is False and field["operators"] == []
    assert all(margin is None for _, margin in _margins(client, reader, limit=50))
    figures = client.get(FIGURES, headers=reader).json()
    assert figures["margin"] is None and figures["marginPercent"] is None
    for params in ({"sort": "margin:asc"}, {"filter": "margin:atLeast:0"}):
        refused = client.get(LIST, headers=reader, params=params)
        assert refused.status_code == 422 and refused.json()["error"]["details"]["reason"] == "field_withheld", refused.text
    refused = client.get(FIGURES, headers=reader, params={"filter": "margin:atLeast:0"})
    assert refused.status_code == 422, refused.text


def test_another_betriebs_cars_never_enter_the_margin(client, engine):
    dealership_id, _cars = _stock(client, engine)
    other = _betrieb(client, engine, name="Garage Andere AG")
    _set_vat_rate(engine, other, Decimal("8.10"))
    _car(engine, other, sale_price="99000.00")
    mine = client.get(FIGURES, headers=_headers(engine, dealership_id, I)).json()["margin"]
    headers = _headers(engine, dealership_id, I)
    assert Decimal(mine) == sum(Decimal(m) for _, m in _margins(client, headers, limit=50) if m is not None)


def test_marge_shows_to_a_reader_of_bestand_with_prices_and_verkauf_ohne_preise(client, engine):
    """`MARGIN_FIGURE` is Bestand's and Verkauf's: the looser setting decides (KAN-872 Q2, Anto
    24.12.2026) — Bestand read with prices shows the margin, and it sorts and filters."""

    dealership_id, _cars = _stock(client, engine)
    reader = _headers(engine, dealership_id, AccessRole.AUDITOR)
    stored = _set(client, dealership_id, _manager(engine, dealership_id), "auditor", "sales", may_read=True, with_prices=False)
    assert stored.status_code == 200, stored.text

    assert any(margin is not None for _, margin in _margins(client, reader, limit=50))
    figures = client.get(FIGURES, headers=reader).json()
    assert figures["margin"] is not None and figures["stockValue"] is not None
    assert client.get(LIST, headers=reader, params={"sort": "margin:desc"}).status_code == 200
