"""KAN-461 PR-4d: the catalogue grid on the list-query layer (ADR-179, FR-UI-01, ADR-060).

Every column the grid shows sorts and filters server-side over the brand's stored tree
(`catalogue_grid`), through `GET /v1/catalogue/variants?sort=…&filter=…`; the grid reads its
schema from `GET /v1/catalogue/variants/grid-schema`. The trim and the CO₂ are not in the tree
and neither sort nor filter, with their reasons. Every column of the tree is read by a grid
column or excluded with its reason.
"""

import importlib.util
import os
import pathlib
import uuid
from decimal import Decimal

import pytest
import sqlalchemy as sa
from sqlalchemy import inspect, select

from app.core.list_query import by_name
from app.core.relative_dates import today_in_session_zone
from app.vehicle.models.catalogue import ModelVariant
from app.vehicle.models.catalogue_tree import CatalogueTreeSnapshot, CatalogueTreeVersion
from app.vehicle.services import catalogue_tree
from app.vehicle.services.catalogue_grid import (
    CATALOGUE_TREE_COLUMNS_READ,
    CATALOGUE_TREE_EXCLUDED_COLUMNS,
    catalogue_variant_columns,
)
from tests import identapi_fixtures as fix
from tests.identapi_support import FakeAutoi
from tests.text_sort_support import text_sort_order
from tests.vehicle.test_catalogue_browse import (
    BRAND,
    TREE_PATH,
    _bearer,
    _connected,
    _fresh_adapter_state,  # noqa: F401 - the autouse fixture that resets the adapter after each test
    _v,
    _versions_tree,
)

QUATTRO, TSI, BASIS = "2.0 TDI Avant quattro", "1.5 TSI", "Basis"


def _this_year() -> int:
    """The session zone's year, read when a test runs (never at import: a run across New Year)."""

    return today_in_session_zone()[0].year


_VERSIONS = pathlib.Path(__file__).resolve().parents[2] / "alembic" / "versions" / "vehicle"
_postgres_only = pytest.mark.skipif(not os.environ.get("DMS_TEST_DATABASE_URL"), reason="Postgres-only (ADR-011)")


def _grid_tree() -> dict:
    """Three versions, each differing in a column the old grid could not sort or filter by."""

    return _versions_tree(
        ("Prüfling", fix.DEMO_MODEL_GROUP_KEY, [
            _v("01911001", QUATTRO, fuel="3", ps=204, gears=7, productionFrom="202103", productionTo="000000",
               typeApprovalNrs=["1AA001"], catalogPrices=[{"modelyear": 2023, "price": 58900}]),
            _v("01911003", TSI, fuel="1", kw=110, ps=150, gears=6, productionFrom="201905", productionTo="202312",
               typeApprovalNrs=["2AB111", "2AB112"],
               catalogPrices=[{"modelyear": 2022, "price": 31000}, {"modelyear": 2023, "price": 33000}]),
        ]),
        ("Muster", "104912", [
            _v("01912001", BASIS, fuel="1", kw=70, ps=90, gears=5, productionFrom="000000", productionTo="000000",
               typeApprovalNrs=[], catalogPrices=[]),
        ]),
    )


@pytest.fixture
def grid(client, db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: _grid_tree()}))
    headers = _bearer(s.connection.tenant_id, s.user.id)

    def get(query: str = ""):
        return client.get(f"/v1/catalogue/variants?brand={BRAND}&mode=record{query}", headers=headers)

    def names(query: str = "") -> list[str]:
        answer = get(query)
        assert answer.status_code == 200, answer.text
        return [v["variantName"] for v in answer.json()["items"]]

    get.names = names  # type: ignore[attr-defined]
    get.headers = headers  # type: ignore[attr-defined]
    get.session = s  # type: ignore[attr-defined]
    return get


def test_every_tree_column_is_read_by_a_grid_column_or_excluded_with_a_reason():
    columns = {c.key for c in inspect(CatalogueTreeVersion).columns}
    read = {column for names in CATALOGUE_TREE_COLUMNS_READ.values() for column in names}
    assert read | set(CATALOGUE_TREE_EXCLUDED_COLUMNS) == columns, "a new tree column is a grid column or excluded"
    assert not read & set(CATALOGUE_TREE_EXCLUDED_COLUMNS)
    assert all(reason.strip() for reason in CATALOGUE_TREE_EXCLUDED_COLUMNS.values())
    assert set(CATALOGUE_TREE_COLUMNS_READ) <= set(by_name(catalogue_variant_columns()))


def test_the_served_schema_says_what_sorts_and_filters(client, grid):
    answer = client.get("/v1/catalogue/variants/grid-schema", headers=grid.headers)
    assert answer.status_code == 200, answer.text
    fields = {f["field"]: f for f in answer.json()["fields"]}
    assert list(fields) == [spec.api_name for spec in catalogue_variant_columns()]
    for absent in ("trim", "co2Gkm"):
        assert fields[absent]["sortable"] is False and fields[absent]["operators"] == [], absent
    assert [name for name, f in fields.items() if not f["sortable"]] == ["trim", "co2Gkm"], (
        "every other column sorts (FR-UI-01)"
    )
    for coded in ("fuelType", "bodyStyle", "drivetrain", "transmission"):
        assert fields[coded]["operators"] == ["equals"], coded
    assert fields["typeApprovals"]["operators"] == ["contains"]
    assert fields["basePrice"]["type"] == "money" and fields["ps"]["type"] == "number"
    assert [name for name, f in fields.items() if f["defaultVisible"]] == [
        "variant", "brand", "modelGroup", "fuelType", "bodyStyle", "transmission", "ps", "productionFrom",
        "productionTo", "doors",
    ], "the grid's default columns, as before"


def _sortable() -> list[str]:
    return [spec.api_name for spec in catalogue_variant_columns() if spec.sortable]


@pytest.mark.parametrize("field", _sortable())
def test_every_sortable_column_sorts_both_ways(grid, field):
    ascending, descending = grid.names(f"&sort={field}:asc"), grid.names(f"&sort={field}:desc")
    assert sorted(ascending) == sorted(descending) == sorted([QUATTRO, TSI, BASIS])


def test_the_columns_the_old_grid_could_not_sort_now_sort_by_what_the_cell_shows(grid):
    assert grid.names("&sort=ps:desc") == [QUATTRO, TSI, BASIS]
    assert grid.names("&sort=basePrice:desc") == [QUATTRO, TSI, BASIS], (
        "the tree's latest list price (58'900, then 33'000 of 2023 over 31'000 of 2022); none last"
    )
    assert grid.names("&sort=basePrice:asc") == [TSI, QUATTRO, BASIS], "a version without a price stays last"
    assert grid.names("&sort=productionFrom:asc") == [TSI, BASIS, QUATTRO], (
        "2019, then Basis' model year 2021 (it has no start of its own), then 2021-03"
    )
    assert grid.names("&sort=productionTo:asc") == [TSI, BASIS, QUATTRO], (
        "2023; still produced has no end: last, then by model (Muster, Prüfling)"
    )
    assert grid.names("&sort=fuelType:asc,variant:desc") == [QUATTRO, BASIS, TSI], "diesel before petrol (the codes)"
    assert grid.names("&sort=variant:asc") == [TSI, QUATTRO, BASIS]
    assert grid.names("&sort=modelGroup:desc") == [TSI, QUATTRO, BASIS], "Prüfling before Muster, then by version"
    assert grid.names("&sort=gears:asc") == [BASIS, TSI, QUATTRO]

    rows = {v["variantName"]: v for v in grid("&sort=productionFrom:asc").json()["items"]}
    assert [rows[n]["modelYearFrom"] for n in (TSI, BASIS, QUATTRO)] == [2019, 2021, 2021], "the cells read as sorted"
    assert rows[TSI]["modelYearTo"] == 2023 and rows[QUATTRO]["modelYearTo"] is None


def test_the_new_column_filters_find_what_the_cells_show(grid):
    assert grid.names("&filter=basePrice:atLeast:40000") == [QUATTRO]
    assert grid.names("&filter=basePrice:between:30000.00,35000.00") == [TSI]
    assert grid.names("&filter=ps:lessThan:100") == [BASIS]
    assert grid.names("&filter=productionFrom:between:2019,2020") == [TSI]
    assert grid.names("&filter=productionTo:equals:2023") == [TSI]
    assert grid.names("&filter=typeApprovals:contains:2ab112") == [TSI], "one number of the list, in any case"
    assert grid.names("&filter=variant:contains:tdi") == [QUATTRO]
    assert grid.names("&filter=modelGroup:equals:muster") == [BASIS]
    assert grid.names("&filter=fuelType:equals:diesel") == [QUATTRO], "a canonical value, through the code map"
    assert grid.names("&filter=brand:contains:test") == [BASIS, TSI, QUATTRO], "the page's brand, every row"
    assert grid.names("&filter=brand:contains:other") == []
    assert grid.names("&filter=gears:atLeast:6&filter=fuelType:equals:petrol") == [TSI], "filters are ANDed"


def test_a_column_filter_is_anded_with_the_scope_and_the_search(grid):
    assert grid.names("&filter=fuelType:equals:petrol&q=basis") == [BASIS]
    assert grid.names("&filter=ps:atLeast:100&filter=kw:atLeast:120") == [QUATTRO]
    assert grid.names(f"&filter=ps:atLeast:100&modelGroupKey={fix.DEMO_MODEL_GROUP_KEY}&yearMax=2020") == [TSI]


def _every_offered_condition() -> list[tuple[str, str, str]]:
    samples = {"text": "a", "number": "1", "money": "1.00"}
    text_set = '%5B%22a%22%5D'  # ["a"], a text set is a JSON array (ADR-377)
    cases = []
    for spec in catalogue_variant_columns():
        for operator in spec.allowed_operators:
            if operator == "isEmpty":
                cases.append((spec.api_name, operator, ""))
                continue
            value = "1,2" if operator == "between" and spec.value_type == "number" else samples[spec.value_type]
            if operator == "in":
                value = text_set
            if operator == "between" and spec.value_type == "money":
                value = "1.00,2.00"
            if spec.api_name in ("fuelType", "bodyStyle", "transmission"):
                value = {"fuelType": "diesel", "bodyStyle": "estate", "transmission": "manual"}[spec.api_name]
            if spec.api_name == "drivetrain":
                value = "awd"
            cases.append((spec.api_name, operator, value))
    return cases


@pytest.mark.parametrize(("field", "operator", "value"), _every_offered_condition())
def test_every_offered_condition_is_applied(grid, field, operator, value):
    query = f"&filter={field}:{operator}" + (f":{value}" if value else "")
    answer = grid(query)
    assert answer.status_code == 200, answer.text


def test_what_the_grid_does_not_offer_is_the_users_422_before_the_tree_is_asked(client, grid):
    for query, reason in (
        ("&sort=trim:asc", "field_not_sortable"),
        ("&sort=co2Gkm:desc", "field_not_sortable"),
        ("&filter=trim:contains:x", "operator_not_allowed"),
        ("&filter=fuelType:is:diesel", "operator_not_allowed"),
        ("&filter=typeApprovals:equals:1AA001", "operator_not_allowed"),
        ("&filter=nonsense:equals:1", "unknown_field"),
        ("&filter=ps:atLeast:many", "invalid_filter_value"),
    ):
        answer = grid(query)
        assert answer.status_code == 422, query
        assert answer.json()["error"]["details"]["reason"] == reason, query
    assert grid.session.fake.api_requests_to(TREE_PATH) == []

    no_connection = client.get(
        f"/v1/catalogue/variants?brand={BRAND}&filter=nonsense:equals:1", headers=_bearer(uuid.uuid4())
    )
    assert no_connection.status_code == 422, "checked before the Betrieb's provider is looked at"


def test_a_coded_value_the_code_map_lacks_is_the_users_422(grid):
    answer = grid("&filter=fuelType:equals:nonsense")
    assert answer.status_code == 422
    assert answer.json()["error"]["details"]["reason"] == "catalogue_filter_value_unknown"


def _load_price_migration():
    (path,) = sorted(_VERSIONS.glob("5b8e2d4a7c91_*.py"))
    spec = importlib.util.spec_from_file_location("kan461_tree_latest_list_price", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@_postgres_only
def test_the_migration_backfills_the_latest_list_price_as_the_store_reads_it(db_session, engine):
    snapshot = CatalogueTreeSnapshot(
        provider_code="auto_i_dat", vehicle_kind_code="01", brand_key="t461", brand="Testmarke", version_count=0,
    )
    db_session.add(snapshot)
    db_session.flush()
    histories = {
        "two years": [{"year": 2022, "price": 31000}, {"year": 2023, "price": 33000}],
        "latest is zero": [{"year": 2023, "price": 58900}, {"year": 2024, "price": 0}],
        "two in one year": [{"year": 2024, "price": 40000}, {"year": 2024, "price": 41000}],
        "none": [],
        "not whole": [{"year": 2025.5, "price": 50000}, {"year": "2026", "price": 52000}, {"year": 2021, "price": 20000}],
        # KAN-1250: the bounds the store and the backfill share (`_latest_entry`, 5b8e2d4a7c91) —
        # a year from 0 below 10^9, a price from 1 below 10^15. Without them the store would read
        # 15000 and 10^15 here, the backfill None and 27000.
        "negative year": [{"year": -1, "price": 15000}],
        "price of 10^15": [{"year": 2024, "price": 10**15}, {"year": 2023, "price": 27000}],
    }
    for n, (name, history) in enumerate(histories.items()):
        db_session.add(CatalogueTreeVersion(
            snapshot_id=snapshot.id, fz_key=f"k{n}", model="M", version=name, catalogue_prices=history,
            type_approval_numbers=[], latest_list_price=None,
        ))
    db_session.commit()

    with engine.begin() as conn:
        conn.execute(sa.text(_load_price_migration()._BACKFILL))

    with engine.connect() as conn:
        stored = dict(conn.execute(sa.text("SELECT version, latest_list_price FROM vehicle_catalogue_tree_version")).all())
    assert stored == {
        "two years": 33000, "latest is zero": 58900, "two in one year": 41000, "none": None, "not whole": 20000,
        "negative year": None, "price of 10^15": 27000,
    }
    assert stored == {name: catalogue_tree._latest(history) for name, history in histories.items()}, (
        "the backfill and the store read a history the same way"
    )


# --- every column, sorted and filtered over more than one page (exit criterion 5 b) --------------

_FIGURES = {  # API field -> the tree version's key
    "ps": "ps", "kw": "kw", "displacementCcm": "displacement", "doors": "doors", "seats": "seats", "gears": "gears",
    "cylinders": "cylinders", "totalKw": "totalKw", "totalPs": "totalPs", "weightEmptyKg": "emptyWeight",
    "weightTotalKg": "totalWeight",
}


def _wide_tree() -> dict:
    """31 versions over two models — more than one page (25) — every figure varying, some missing."""

    import random

    rng = random.Random(461)
    models: dict[str, list[dict]] = {"Muster": [], "Pruefling": []}
    for n in range(31):
        figures = {key: (None if rng.random() < 0.15 else rng.randint(1, 400)) for key in _FIGURES.values()}
        year = rng.randint(1995, 2025)
        ended = rng.random() < 0.5
        priced = rng.random() < 0.8
        models["Muster" if n % 2 else "Pruefling"].append(_v(
            f"0191{n:04d}", f"version {rng.randint(100, 999)} {n:02d}",
            fuel=rng.choice(["1", "3"]), body=rng.choice(["1", "5"]), gearbox=rng.choice(["1", "5"]),
            drive=rng.choice(["1", "2", "5"]),
            productionFrom=f"{year}{rng.randint(1, 12):02d}",
            productionTo=f"{year + rng.randint(0, 6)}{rng.randint(1, 12):02d}" if ended else "000000",
            typeApprovalNrs=[] if rng.random() < 0.2 else [f"{rng.randint(1, 9)}X{rng.randint(100, 999)}"],
            catalogPrices=[{"modelyear": year, "price": rng.randint(10_000, 90_000)}] if priced else [],
            **figures,
        ))
    return _versions_tree(*((name, key, versions) for (name, versions), key in zip(models.items(), ("104912", "104913"), strict=True)))


def _cell(row: dict, field: str):
    """What the cell of `field` shows for an API row, as a comparable value (None: no value)."""

    if field in _FIGURES:
        return row["spec"][field]
    return {
        "variant": lambda: row["variantName"],
        "brand": lambda: row["brandDisplayName"],
        "modelGroup": lambda: row["modelGroupName"],
        "fuelType": lambda: row["fuelType"], "bodyStyle": lambda: row["bodyStyle"],
        "drivetrain": lambda: row["drivetrain"], "transmission": lambda: row["transmission"],
        "basePrice": lambda: Decimal(row["currentPrice"]["amount"]) if row["currentPrice"] else None,
        "productionFrom": lambda: row["modelYearFrom"],
        "productionTo": lambda: row["modelYearTo"],
        "typeApprovals": lambda: ", ".join(row["typeApprovalNumbers"]).lower() or None,
    }[field]()


@pytest.fixture
def wide(client, db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: _wide_tree()}))
    headers = _bearer(s.connection.tenant_id, s.user.id)

    def rows(query: str = "") -> list[dict]:
        found: list[dict] = []
        cursor: str | None = "1"
        while cursor is not None:
            answer = client.get(f"/v1/catalogue/variants?brand={BRAND}&mode=record{query}&cursor={cursor}", headers=headers)
            assert answer.status_code == 200, answer.text
            found += answer.json()["items"]
            cursor = answer.json()["nextCursor"]
        return found

    assert len(rows()) == 31
    return rows


# The word columns sort under the collation (ADR-190): the database says their order.
_WORD_COLUMNS = {"variant", "brand", "modelGroup"}


@pytest.mark.parametrize("field", _sortable())
def test_every_column_sorts_both_ways_across_pages_values_less_last(wide, db_session, field):
    for direction in ("asc", "desc"):
        values = [_cell(row, field) for row in wide(f"&sort={field}:{direction}")]
        known = [v for v in values if v is not None]
        assert len(values) == 31, (field, direction)
        missing = [None] * (len(values) - len(known))
        if field == "productionTo" and direction == "desc":
            # KAN-1257: «Laufend» is the latest end of all: first descending, last ascending.
            assert values == missing + known, "still-produced versions first, descending"
        else:
            assert values == known + missing, f"{field}:{direction}: values-less rows last"
        expected = (
            text_sort_order(db_session, known, descending=direction == "desc")
            if field in _WORD_COLUMNS
            else sorted(known, reverse=direction == "desc")
        )
        assert known == expected, f"{field}:{direction}"


def _number_cases() -> list[tuple[str, str]]:
    return [
        (spec.api_name, operator)
        for spec in catalogue_variant_columns()
        if spec.value_type in ("number", "money")
        for operator in spec.allowed_operators
        if operator != "isEmpty"
    ]


@pytest.mark.parametrize(("field", "operator"), _number_cases())
def test_every_number_condition_keeps_exactly_the_rows_whose_cell_matches(wide, field, operator):
    everything = wide()
    known = sorted({_cell(row, field) for row in everything} - {None})
    low, high = known[len(known) // 3], known[2 * len(known) // 3]
    money = field == "basePrice"
    text = (lambda v: f"{v:.2f}") if money else str
    value = f"{text(low)},{text(high)}" if operator == "between" else text(high)
    keep = {
        "equals": lambda v: v == high, "greaterThan": lambda v: v > high, "lessThan": lambda v: v < high,
        "atLeast": lambda v: v >= high, "atMost": lambda v: v <= high, "between": lambda v: low <= v <= high,
    }[operator]

    def kept(cell) -> bool:
        if cell is None:
            # KAN-1257: a still-produced version («Laufend») ends in every year from this year on.
            return field == "productionTo" and any(keep(year) for year in range(_this_year(), _this_year() + 3000))
        return keep(cell)

    expected = sorted(row["id"] for row in everything if kept(_cell(row, field)))
    found = sorted(row["id"] for row in wide(f"&filter={field}:{operator}:{value}"))
    assert found == expected and (operator != "equals" or expected), (field, operator, value)


@pytest.mark.parametrize("field", ["variant", "modelGroup", "typeApprovals"])
def test_the_text_conditions_keep_exactly_the_rows_whose_cell_matches(wide, field):
    everything = wide()
    sample = next(_cell(row, field) for row in everything if _cell(row, field))
    part = sample.split(", ")[0][1:4]
    spec = by_name(catalogue_variant_columns())[field]
    for operator, value, keep in (
        ("contains", part, lambda v: v is not None and part.lower() in v.lower()),
        ("equals", sample, lambda v: v is not None and v.lower() == sample.lower()),
        ("notEquals", sample, lambda v: v is None or v.lower() != sample.lower()),
    ):
        if operator not in spec.allowed_operators:
            continue
        expected = sorted(row["id"] for row in everything if keep(_cell(row, field)))
        found = sorted(row["id"] for row in wide(f"&filter={field}:{operator}:{value}"))
        assert found == expected and expected, (field, operator, value)
    if field == "typeApprovals":
        assert wide('&filter=typeApprovals:contains:%5B') == [], "the list's punctuation is never matched"
        assert wide('&filter=typeApprovals:contains:%22') == []


# --- «Laufend» counts as reaching any year (KAN-1257; Anto, 2026-12-21, option 1) -------------


def test_a_still_produced_version_counts_as_reaching_any_end_year(grid):
    """QUATTRO and Basis are still produced («Laufend»), TSI ended in 2023. A condition on
    «Baujahr bis» keeps a still-produced version whenever the years from this year on meet it."""

    year = _this_year()
    assert grid.names("&filter=productionTo:atLeast:2023") == [BASIS, TSI, QUATTRO], "every version still built"
    assert grid.names(f"&filter=productionTo:atLeast:{year + 50}") == [BASIS, QUATTRO]
    assert grid.names(f"&filter=productionTo:greaterThan:{year + 50}") == [BASIS, QUATTRO]
    assert grid.names(f"&filter=productionTo:equals:{year}") == [BASIS, QUATTRO], "still built this year"
    assert grid.names("&filter=productionTo:equals:2023") == [TSI], "a past year is an ended version's only"
    assert grid.names(f"&filter=productionTo:atMost:{year - 1}") == [TSI]
    assert grid.names(f"&filter=productionTo:atMost:{year}") == [BASIS, TSI, QUATTRO]
    assert grid.names(f"&filter=productionTo:lessThan:{year}") == [TSI]
    assert grid.names(f"&filter=productionTo:lessThan:{year + 1}") == [BASIS, TSI, QUATTRO]
    assert grid.names(f"&filter=productionTo:between:2020,{year - 1}") == [TSI]
    assert grid.names(f"&filter=productionTo:between:2020,{year}") == [BASIS, TSI, QUATTRO]
    assert grid.names("&filter=productionTo:between:2024,2025") == ([] if year > 2025 else [BASIS, QUATTRO])


def test_a_still_produced_version_sorts_as_the_latest_end(grid):
    assert grid.names("&sort=productionTo:asc") == [TSI, BASIS, QUATTRO], "2023, then «Laufend» (by model)"
    assert grid.names("&sort=productionTo:desc") == [BASIS, QUATTRO, TSI], "«Laufend» first, then 2023"
    rows = {v["variantName"]: v for v in grid("&sort=productionTo:desc").json()["items"]}
    assert rows[BASIS]["modelYearTo"] is None and rows[QUATTRO]["modelYearTo"] is None, "the cell reads «Laufend»"


def _generation_tree() -> dict:
    """«Alt» is a generation that ended in 2019; its version has no end of its own. «Neu» is still
    built."""

    return fix.tree_body(fix.tree_brand(models=[
        {"model": "Alt", "modelFr": None, "modelGroupKey": "104990", "productionYearFrom": "2012",
         "productionYearTo": "2019", "versions": [_v("01919001", "Alt 1.6", productionFrom="201203", productionTo="000000")]},
        {"model": "Neu", "modelFr": None, "modelGroupKey": "104991", "productionYearFrom": "2021",
         "productionYearTo": "0000", "versions": [_v("01919002", "Neu 2.0", productionFrom="202104", productionTo="000000")]},
    ]))


def test_a_version_without_an_end_of_its_own_ends_with_its_generation(client, db_session, monkeypatch):
    """KAN-1257 (Anto, 2026-12-21; KAN-989): a version with no end of its own ends with its
    generation — the cell, the filter and the sort read the generation's year, never «Laufend»."""

    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: _generation_tree()}))
    headers = _bearer(s.connection.tenant_id, s.user.id)

    def rows(query: str) -> list[dict]:
        answer = client.get(f"/v1/catalogue/variants?brand={BRAND}&mode=record{query}", headers=headers)
        assert answer.status_code == 200, answer.text
        return answer.json()["items"]

    def names(query: str) -> list[str]:
        return [v["variantName"] for v in rows(query)]

    cells = {v["variantName"]: (v["modelYearTo"], v["inProduction"]) for v in rows("")}
    assert cells == {"Alt 1.6": (2019, False), "Neu 2.0": (None, True)}, "the cell reads the generation's end"
    year = _this_year()
    assert names(f"&filter=productionTo:atLeast:{year}") == ["Neu 2.0"], "an ended generation is not «Laufend»"
    assert names("&filter=productionTo:equals:2019") == ["Alt 1.6"]
    assert names("&filter=productionTo:atMost:2019") == ["Alt 1.6"]
    assert names("&sort=productionTo:asc") == ["Alt 1.6", "Neu 2.0"]
    assert names("&sort=productionTo:desc") == ["Neu 2.0", "Alt 1.6"]
    assert names(f"&yearMin={year}") == ["Neu 2.0"], "the year filter agrees (KAN-989)"

    # Stored too (KAN-1283, Anto 2026-12-21, option 1): every read of the variant shows the same end.
    stored = db_session.scalar(select(ModelVariant).where(ModelVariant.name == "Alt 1.6"))
    db_session.refresh(stored)
    assert stored.model_year_to == 2019
    opened = client.get(f"/v1/catalogue/variants/{stored.id}", headers=headers)
    assert opened.status_code == 200 and opened.json()["modelYearTo"] == 2019


def test_a_fraction_of_a_year_is_no_year_a_still_produced_version_reaches(grid):
    year = _this_year()
    assert grid.names(f"&filter=productionTo:equals:{year}.5") == []
    assert grid.names(f"&filter=productionTo:between:{year}.2,{year}.8") == []
    assert grid.names(f"&filter=productionTo:between:{year}.2,{year + 1}") == [BASIS, QUATTRO]


def _startless_tree() -> dict:
    """«Ohne» is a model with no first year, its version with no start of its own; «Mit» has both."""

    return fix.tree_body(fix.tree_brand(models=[
        {"model": "Ohne", "modelFr": None, "modelGroupKey": "104992", "productionYearFrom": "0000",
         "productionYearTo": "0000", "versions": [_v("01919003", "Ohne 1.0", productionFrom="000000", productionTo="000000")]},
        {"model": "Mit", "modelFr": None, "modelGroupKey": "104993", "productionYearFrom": "2018",
         "productionYearTo": "0000", "versions": [_v("01919004", "Mit 1.4", productionFrom="201806", productionTo="202212")]},
    ]))


def test_baujahr_von_offers_nur_leere_and_baujahr_bis_says_why_it_does_not(client, db_session, monkeypatch):
    """KAN-1288 (ADR-377 (2), KAN-1287): «Baujahr von» can be empty — neither the version nor its model
    names a start — and offers «Nur leere». «Baujahr bis» does not: its empty end is «Laufend», which
    «Nur aktuelle Modelle» already lists (KAN-1257)."""

    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: _startless_tree()}))
    headers = _bearer(s.connection.tenant_id, s.user.id)

    def get(query: str):
        return client.get(f"/v1/catalogue/variants?brand={BRAND}&mode=record{query}", headers=headers)

    fields = {f["field"]: f for f in client.get("/v1/catalogue/variants/grid-schema", headers=headers).json()["fields"]}
    assert "isEmpty" in fields["productionFrom"]["operators"]
    assert "isEmpty" not in fields["productionTo"]["operators"]
    assert set(fields["productionTo"]["operators"]) == {"equals", "greaterThan", "lessThan", "atLeast", "atMost", "between"}

    answer = get("&filter=productionFrom:isEmpty")
    assert answer.status_code == 200, answer.text
    assert [v["variantName"] for v in answer.json()["items"]] == ["Ohne 1.0"]
    assert answer.json()["items"][0]["modelYearFrom"] is None, "the cell shows no year"

    refused = get("&filter=productionTo:isEmpty")
    assert refused.status_code == 422
    assert refused.json()["error"]["details"]["reason"] == "operator_not_allowed"
