"""KAN-1204 (UIR-01 PR 1; ADR-377 (2), (3)) — the list-query layer applies the
filters the new filter editor makes: a set of values on one field, both bounds
of a number or a date as one filter, and «Nur leere» as its own condition.

`test_kan461_stock_grid.py` runs every condition of every Stock field against
an independent evaluation; these are the edges it does not reach: a text value
holding a comma, an empty text, a day bound at the edge of the day, a bound
against a record without a value, and every refusal. Over HTTP, on Postgres.
"""

import datetime as dt
import json
import uuid

import pytest

from app.core.auth import AccessRole
from app.core.errors import UnprocessableEntityError
from app.core.list_query import MAX_SET_VALUES, NOT_YET_SERVED, ColumnSpec, filter_clause, grid_schema, parse_filters
from app.core.relative_dates import start_of_day
from app.inventory.models.stock_item import LifecycleStatus, ReservationState, StockItem, StockItemCondition
from app.inventory.services.stock_grid import STOCK_ITEM_COLUMNS
from tests.cross_context.test_grid_exclusion_filters import _headers

LIST = "/v1/inventory/stock-items"


def _car(tenant_id, **values) -> StockItem:
    return StockItem(
        tenant_id=tenant_id, stock_number=values.pop("stock_number", ""), vehicle_label="",
        lifecycle_status=LifecycleStatus.PIPELINE, reservation_state=ReservationState.NONE,
        condition=StockItemCondition.USED, **values,
    )


@pytest.fixture
def cars(db_session):
    tenant_id = uuid.uuid4()
    rows = {
        "comma": _car(tenant_id, stock_number="L-1", location_label="Zürich, Altstetten", odometer_km=10_000,
                      purchase_date=dt.date(2026, 3, 1)),
        "plain": _car(tenant_id, stock_number="L-2", location_label="Zürich", odometer_km=20_000,
                      purchase_date=dt.date(2026, 3, 31)),
        "empty": _car(tenant_id, stock_number="L-3", location_label="", odometer_km=None, purchase_date=None),
        "none": _car(tenant_id, stock_number="L-4", location_label=None, odometer_km=30_000,
                     purchase_date=dt.date(2026, 4, 1)),
    }
    db_session.add_all(rows.values())
    # Another Betrieb's car with every value the filters ask for: never listed.
    db_session.add(_car(uuid.uuid4(), stock_number="L-9", location_label="Zürich", odometer_km=None))
    db_session.commit()
    return tenant_id, {name: str(row.id) for name, row in rows.items()}


def _listed(client, tenant_id, *filters: str) -> set[str]:
    response = client.get(LIST, params={"filter": list(filters), "limit": 50},
                          headers=_headers(tenant_id, AccessRole.INVENTORY))
    assert response.status_code == 200, response.text
    return {item["id"] for item in response.json()["items"]}


def test_a_text_set_takes_a_value_that_holds_a_comma(client, cars):
    tenant_id, ids = cars
    chosen = json.dumps(["zürich, altstetten", "Bern"])
    assert _listed(client, tenant_id, f"locationLabel:in:{chosen}") == {ids["comma"]}
    assert _listed(client, tenant_id, 'locationLabel:in:["ZÜRICH"]') == {ids["plain"]}


def test_nur_leere_finds_no_value_and_an_empty_text_and_nothing_else(client, cars):
    tenant_id, ids = cars
    assert _listed(client, tenant_id, "locationLabel:isEmpty") == {ids["empty"], ids["none"]}
    assert _listed(client, tenant_id, "odometerKm:isEmpty") == {ids["empty"]}
    assert _listed(client, tenant_id, "purchaseDate:isEmpty") == {ids["empty"]}


def test_a_set_with_leer_keeps_the_records_without_a_value_beside_the_values_ticked(client, cars):
    """KAN-1204 PR 3b (ADR-397): a set's «(leer)» is its empty member — no value, or an empty text."""

    tenant_id, ids = cars
    assert _listed(client, tenant_id, 'locationLabel:in:["", "Zürich"]') == {ids["plain"], ids["empty"], ids["none"]}
    assert _listed(client, tenant_id, 'locationLabel:in:[""]') == {ids["empty"], ids["none"]}


def test_an_enums_leer_is_its_empty_code_and_only_where_it_can_be_empty():
    from app.contact.models.contact import Contact
    from app.contact.services.contact_grid import CONTACT_COLUMNS

    [item] = parse_filters(["salutation:in:,frau"], CONTACT_COLUMNS)
    assert item.value == ["", "frau"]
    sql = str(filter_clause(item).compile(compile_kwargs={"literal_binds": True})).lower()
    assert "salutation is null" in sql and " in (" in sql
    assert Contact.salutation.property.columns[0].nullable
    with pytest.raises(UnprocessableEntityError) as refused:  # NOT NULL enum: no «(leer)»
        parse_filters(["condition:in:,used"], STOCK_ITEM_COLUMNS)
    assert refused.value.details["reason"] == "invalid_filter_value"


def test_both_bounds_are_one_filter_each_day_included_and_a_bound_drops_a_record_without_a_value(client, cars):
    tenant_id, ids = cars
    assert _listed(client, tenant_id, "purchaseDate:between:2026-03-01,2026-03-31") == {ids["comma"], ids["plain"]}
    assert _listed(client, tenant_id, "purchaseDate:atLeast:2026-03-31") == {ids["plain"], ids["none"]}
    assert _listed(client, tenant_id, "purchaseDate:atMost:2026-03-31") == {ids["comma"], ids["plain"]}
    assert _listed(client, tenant_id, "odometerKm:between:10000,20000") == {ids["comma"], ids["plain"]}
    assert _listed(client, tenant_id, "odometerKm:atMost:20000") == {ids["comma"], ids["plain"]}
    # «ist nicht» keeps a record without a value, as before (ADR-102).
    assert _listed(client, tenant_id, "locationLabel:notEquals:Zürich") == {ids["comma"], ids["empty"], ids["none"]}


def test_a_datetime_bound_covers_the_whole_day_in_the_session_zone(client, db_session, cars):
    tenant_id, ids = cars
    day = dt.date(2026, 3, 10)
    first, last = start_of_day(day), start_of_day(day + dt.timedelta(days=1)) - dt.timedelta(microseconds=1)
    for name, moment in (("comma", first), ("plain", last), ("none", last + dt.timedelta(microseconds=1))):
        db_session.get(StockItem, uuid.UUID(ids[name])).in_stock_at = moment
    db_session.commit()

    assert _listed(client, tenant_id, "inStockAt:between:2026-03-10,2026-03-10") == {ids["comma"], ids["plain"]}
    assert _listed(client, tenant_id, "inStockAt:atLeast:2026-03-11") == {ids["none"]}
    assert _listed(client, tenant_id, "inStockAt:atMost:2026-03-10") == {ids["comma"], ids["plain"]}


@pytest.mark.parametrize(
    "predicate",
    [
        "locationLabel:in:Zürich",  # not a JSON array
        "locationLabel:in:[]",
        'locationLabel:in:["", ""]',  # «(leer)» twice
        'stockNumber:in:["", "L-1"]',  # always holds a value: no «(leer)» (ADR-397)
        "locationLabel:in:[1]",
        "locationLabel:in:" + json.dumps(["x"] * (MAX_SET_VALUES + 1)),
        "locationLabel:in:" + json.dumps(["x" * 201]),
        "purchaseDate:between:2026-04-01,2026-03-01",
        "purchaseDate:between:2026-03-01",
        "purchaseDate:atLeast:01.03.2026",
        "locationLabel:isEmpty:x",
        "condition:in:" + ",".join(["used"] * (MAX_SET_VALUES + 1)),
    ],
)
def test_a_malformed_set_or_bound_is_refused_with_its_reason(client, cars, predicate):
    tenant_id, _ids = cars
    response = client.get(LIST, params={"filter": predicate}, headers=_headers(tenant_id, AccessRole.INVENTORY))
    assert response.status_code == 422, response.text
    assert response.json()["error"]["details"]["reason"] == "invalid_filter_value"


def test_nur_leere_is_not_offered_on_a_column_that_always_holds_a_value():
    specs = {spec.api_name: spec for spec in STOCK_ITEM_COLUMNS}
    assert "isEmpty" in specs["expectedDelivery"].allowed_operators  # a nullable column
    assert "isEmpty" not in specs["condition"].allowed_operators  # NOT NULL enum
    # Anto, 2026-12-21, «A» (ADR-397): never on a column that always holds a value, a NOT NULL text included.
    assert "isEmpty" not in specs["stockNumber"].allowed_operators
    assert "isEmpty" in specs["locationLabel"].allowed_operators  # a nullable text
    assert "isEmpty" not in specs["ageingBucket"].allowed_operators  # derived: its builder does not answer it


def test_nur_leere_is_not_offered_on_a_worked_out_expression():
    """A CASE over a NOT NULL status (the Sales list's `status`) never finds an empty record: a
    worked-out expression is not offered «Nur leere» unless its spec names it."""

    from app.sales.services.deal_grid import DEAL_COLUMNS

    status = next(spec for spec in DEAL_COLUMNS if spec.api_name == "status")
    assert status.filter_builder is None and "isEmpty" not in status.allowed_operators


def test_the_schema_serves_what_the_kit_editor_offers_and_holds_a_texts_set_back():
    """Served since UIR-01 PR 3e: a date's bounds and «Nur leere», which the kit's one filter editor
    offers. A text's set stays applied but unserved: the editor offers it only with the values to tick,
    which no endpoint gives yet (ADR-397); an enum's set was served before."""

    served = {field.field: field.operators for field in grid_schema(STOCK_ITEM_COLUMNS).fields}
    assert "in" not in served["locationLabel"] and "isEmpty" in served["locationLabel"]
    assert {"atLeast", "atMost", "between", "isEmpty"} <= set(served["purchaseDate"])
    assert {"atLeast", "atMost", "between"} <= set(served["odometerKm"])  # served before KAN-1204
    assert NOT_YET_SERVED == {("text", "in")}


def test_a_derived_column_answers_the_new_conditions_through_its_own_builder():
    """A builder written before ADR-377 is asked only for the conditions it knows: a set is its
    `equals` ORed, a day's bounds are its `after` the day before and `before` the day after."""

    asked: list[tuple[str, object]] = []

    def builder(operator, value):
        asked.append((operator, value))
        return StockItem.vin.is_(None)

    text = ColumnSpec("x", None, "text", "x", sort_column=StockItem.vin, filter_builder=builder)
    day = ColumnSpec("d", None, "date", "d", sort_column=StockItem.purchase_date, filter_builder=builder)
    assert "isEmpty" not in text.allowed_operators and "in" in text.allowed_operators

    for item in parse_filters(['x:in:["a", "b, c"]', "d:between:2026-03-01,2026-03-31"], (text, day)):
        filter_clause(item)
    assert asked == [
        ("equals", "a"), ("equals", "b, c"),
        ("after", dt.date(2026, 2, 28)), ("before", dt.date(2026, 4, 1)),
    ]


def test_a_number_set_is_not_a_condition():
    """ADR-377 (2): the values to tick are offered where a field has a known set (an enum, a
    text); a number takes its bounds."""

    odometer = next(spec for spec in STOCK_ITEM_COLUMNS if spec.api_name == "odometerKm")
    assert "in" not in odometer.allowed_operators


def test_a_derived_columns_leer_is_its_own_nur_leere():
    """A derived column that names «Nur leere» in `operators` answers a set's «(leer)» through its
    builder's own `isEmpty`, beside its `equals` for the values ticked (ADR-397)."""

    asked: list[tuple[str, object]] = []

    def builder(operator, value):
        asked.append((operator, value))
        return StockItem.vin.is_(None)

    derived = ColumnSpec(
        "x", None, "text", "x", sort_column=StockItem.vin, filter_builder=builder,
        operators=("equals", "in", "isEmpty"), operators_reason="a test-only derived column",
    )
    [item] = parse_filters(['x:in:["", "a"]'], (derived,))
    filter_clause(item)
    assert asked == [("isEmpty", None), ("equals", "a")]
