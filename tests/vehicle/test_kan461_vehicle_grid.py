"""KAN-461 PR-3 — every Vehicles grid column sortable and filterable, from one
served registry (FR-UI-01, FR-V-16, ADR-058, ADR-060, ADR-179).

As Stock's and Contacts': the registry holds every persisted `vehicle_mdm`
column or names why not; every field the schema serves sorts both ways,
paged; every condition it serves filters, and the rows are the ones an
independent evaluation of the predicate picks. The worked-out columns —
the catalogue's make, model and variant, the current mileage, the
equipment lists — are evaluated here from the rows themselves. Over HTTP,
on Postgres (the equipment lists are Postgres JSON functions).
"""

import datetime as dt
import os
import uuid
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import inspect

from app.core.auth import AccessRole
from app.core.base import utcnow
from app.core.list_query import OPERATORS_BY_TYPE
from app.core.text_collation import is_plain_text_column
from app.vehicle.models.catalogue import Brand, ModelGroup, ModelVariant
from app.vehicle.models.vehicle_history import OdometerSource, VehicleOdometerReading
from app.vehicle.models.vehicle_mdm import (
    CatalogueMatchStatus,
    VehicleIdentifierKind,
    VehicleMdm,
    VehicleStatus,
)
from app.vehicle.schemas.vehicle_mdm import VehicleListItem
from app.vehicle.services.vehicle_grid import VEHICLE_COLUMNS, VEHICLE_EXCLUDED_COLUMNS
from tests.cross_context.test_grid_exclusion_filters import _headers
from tests.text_sort_support import text_sort_order

pytestmark = pytest.mark.skipif(
    not os.environ.get("DMS_TEST_DATABASE_URL"),
    reason="the equipment columns are Postgres JSON functions; the SQLite fast lane does not count (ADR-011)",
)

ZURICH = ZoneInfo("Europe/Zurich")
SPECS = {spec.api_name: spec for spec in VEHICLE_COLUMNS}
SEARCH = "/v1/vehicle-mdm/search"
ROWS = 7
_DAY_OFFSETS = [0, None, -3, -40, -400, 10, -3]  # days from today; None = no value
_EQUIPMENT = {
    "ausstattungCodes": ("ausstattung_codes", [["B12", "a01"], None, ["Zx9"], [], ["c3", "b12"], None, ["Ä7"]]),
    "extras": ("extras", [["Sitzheizung"], ["sitzheizung", "Navi"], None, ["Anhängerkupplung"], [], ["Navi"], None]),
    "eigenschaften": ("eigenschaften", [None, ["Unfallwagen"], ["Nichtraucher"], None, ["unfallwagen"], [], ["Garage"]]),
    "providerAusstattung": (
        "provider_ausstattung",
        [{"de": "Leder", "fr": "Cuir"}, None, {"de": "Stoff"}, {}, {"it": "Pelle", "de": "leder"}, None, {"en": "Alcantara"}],
    ),
}


# --- The registry is complete ---------------------------------------------------------------


def test_every_persisted_vehicle_column_is_a_grid_column_or_excluded_with_a_reason():
    persisted = {column.key for column in inspect(VehicleMdm).columns if not column.key.startswith("grid_")}
    registered = {
        spec.column.key for spec in VEHICLE_COLUMNS if spec.column is not None and not spec.column.key.startswith("grid_")
    } | {attribute for attribute, _values in _EQUIPMENT.values()}
    excluded = set(VEHICLE_EXCLUDED_COLUMNS)

    assert registered & excluded == set()
    assert persisted - registered - excluded == set(), "decide: a grid column, or excluded with its reason"
    assert (registered | excluded) - persisted == set()
    assert all(reason.strip() for reason in VEHICLE_EXCLUDED_COLUMNS.values())


def test_every_grid_column_is_a_field_of_the_list_item():
    read_fields = {field.alias or name for name, field in VehicleListItem.model_fields.items()}
    camel = {"".join(p if i == 0 else p.title() for i, p in enumerate(name.split("_"))) for name in read_fields}
    missing = {
        name for name in SPECS
        # The list item names the status `vehicleStatus` and the match status as stored.
        if name not in camel
    }
    assert missing == set()


def test_every_vehicle_grid_column_sorts():
    assert [spec.api_name for spec in VEHICLE_COLUMNS if not spec.sortable] == []


def test_the_kontrollschild_is_no_column():
    """No Kontrollschild column, sort or filter yet: ADR-361 lifted ADR-085's
    not-enumerable rule, and the column comes with KAN-947 (KAN-1129 PR-4), which
    inverts this test. Until then the search box finds a plate by exact match."""

    assert not any("plate" in name.lower() or "kontrollschild" in name.lower() for name in SPECS)


# --- The served schema ------------------------------------------------------------------------


def test_the_grid_schema_serves_the_registry(client):
    response = client.get("/v1/vehicle-mdm/grid-schema", headers=_headers(uuid.uuid4(), AccessRole.SALES))

    assert response.status_code == 200, response.text
    fields = {field["field"]: field for field in response.json()["fields"]}
    assert set(fields) == set(SPECS)
    assert fields["mileage"] == {
        "field": "mileage", "type": "number", "operators": list(OPERATORS_BY_TYPE["number"]), "sortable": True,
        "labelKey": "vehiclesList.columns.mileage", "defaultVisible": True, "options": None,
    }
    assert fields["vehicleStatus"]["options"] == [
        {"value": code.value, "labelKey": f"vehiclesList.status.{code.value}"} for code in VehicleStatus
    ]
    assert fields["identifierKind"]["options"] == [
        {"value": code.value, "labelKey": f"vehiclesList.identifierKind.{code.value}"} for code in VehicleIdentifierKind
    ]
    # FR-V-16's default set, the plate aside (vehicle_grid's docstring).
    assert {name for name, field in fields.items() if field["defaultVisible"]} == {
        "vehicleNumber", "vin", "make", "model", "variant", "firstRegistrationDate", "mileage", "vehicleStatus",
    }


# --- The seeded vehicles -------------------------------------------------------------------------


def _variants(db) -> list[ModelVariant | None]:
    """Make, model and variant that tie, differ in case and accent, and are missing."""

    brands = {name: Brand(code=f"b-{name.lower()}-{uuid.uuid4().hex[:6]}", display_name=name)
              for name in ("Škoda", "audi", "BMW")}
    db.add_all(brands.values())
    db.flush()
    groups = {
        ("Škoda", "Octavia"): None, ("audi", "A4"): None, ("BMW", "x3"): None, ("BMW", "3er"): None,
    }
    for key in groups:
        groups[key] = ModelGroup(brand_id=brands[key[0]].id, name=key[1])
    db.add_all(groups.values())
    db.flush()
    spec = [
        (("Škoda", "Octavia"), "2.0 TDI Style"),
        None,
        (("audi", "A4"), "Avant 40 TFSI"),
        (("BMW", "x3"), "xDrive20d"),
        (("BMW", "3er"), "320i"),
        (("audi", "A4"), "avant 40 tfsi"),
        None,
    ]
    variants: list[ModelVariant | None] = []
    for entry in spec:
        if entry is None:
            variants.append(None)
            continue
        variant = ModelVariant(model_group_id=groups[entry[0]].id, name=entry[1], model_year_from=2020)
        db.add(variant)
        db.flush()
        variants.append(variant)
    return variants


_READINGS = [
    [(-30, 12000), (-2, 15000)],  # the latest by date wins
    [],
    [(-10, 45000)],
    [(-5, 80000), (-1, 70000)],  # a lower later reading is still the current one (FR-V-07)
    [(-3, 12000)],
    [],
    [(-400, 999)],
]


@pytest.fixture
def vehicles(db_session):
    """Seven live records with every grid column filled with values that tie,
    differ in case, and are missing; a merged-away record beside them."""

    now = utcnow()
    today = now.astimezone(ZURICH).date()
    variants = _variants(db_session)
    statuses = list(VehicleStatus)
    ids = []
    for i in range(ROWS):
        chassis = i == 3
        offset = _DAY_OFFSETS[i]
        vehicle = VehicleMdm(
            vin=f"CH{i:04d}" if chassis else f"WVWZZZ1KZAW{(i * 37) % 97:06d}",
            identifier_kind=VehicleIdentifierKind.CHASSIS_NUMBER if chassis else VehicleIdentifierKind.VIN,
            chassis_make_key="bmw" if chassis else None,
            vehicle_number=f"F-{1000 + (i * 53) % 89:04d}",
            stammnummer=None if i in (1, 5) else f"{100 + i * 7:03d}{i:03d}{i:03d}",
            type_approval_number=None if i in (2, 6) else ["1BA123", "1ba124", "2CC999", "1BA123", "9ZZ001", None, None][i],
            first_registration_date=dt.date(1975, 6, 1) if chassis else (
                None if offset is None else today + dt.timedelta(days=offset)
            ),
            catalogue_variant_id=variants[i].id if variants[i] else None,
            catalogue_match_status=CatalogueMatchStatus.MATCHED if variants[i] else CatalogueMatchStatus.UNVERIFIED,
            vehicle_status=statuses[(i * 2) % len(statuses)],
            created_at=now + dt.timedelta(days=offset or 0, hours=-i),
            updated_at=now + dt.timedelta(days=offset if offset is not None else -1, hours=-i),
        )
        for attribute, values in _EQUIPMENT.values():
            setattr(vehicle, attribute, values[i])
        db_session.add(vehicle)
        db_session.flush()
        for days, value in _READINGS[i]:
            db_session.add(VehicleOdometerReading(
                vehicle_id=vehicle.id, value=value, reading_date=today + dt.timedelta(days=days),
                source=OdometerSource.MANUAL, recording_tenant_id=uuid.uuid4(),
            ))
        ids.append(vehicle.id)
    survivor = db_session.get(VehicleMdm, ids[0])
    merged = VehicleMdm(
        vin="WVWZZZ1KZAW999999", vehicle_number="F-9999", merged_into_vehicle_id=survivor.id,
        vehicle_status=VehicleStatus.ACTIVE,
    )
    db_session.add(merged)
    db_session.commit()
    return {vehicle_id: db_session.get(VehicleMdm, vehicle_id) for vehicle_id in ids}


def _mileage(vehicle: VehicleMdm) -> int | None:
    index = vehicle.vehicle_number
    for i in range(ROWS):
        if f"F-{1000 + (i * 53) % 89:04d}" == index:
            readings = sorted(_READINGS[i])
            return readings[-1][1] if readings else None
    raise AssertionError(index)


def _values(spec, vehicle: VehicleMdm) -> list[str]:
    """An equipment column's texts: a list's values, the provider text's languages."""

    raw = getattr(vehicle, _EQUIPMENT[spec.api_name][0])
    if not raw:
        return []
    return list(raw.values()) if isinstance(raw, dict) else list(raw)


def _key(spec, vehicle: VehicleMdm, engine=None):
    name = spec.api_name
    if name == "make":
        return vehicle.make
    if name == "model":
        return vehicle.model
    if name == "variant":
        return vehicle.trim
    if name == "mileage":
        return _mileage(vehicle)
    if name in _EQUIPMENT:
        values = _values(spec, vehicle)
        if not values:
            return None
        # An equipment column sorts by its first value in the collation's order.
        return text_sort_order(engine, values)[0] if engine is not None else values
    return getattr(vehicle, spec.column.key)


def _pages(client, headers, **params) -> list[str]:
    ids: list[str] = []
    cursor = None
    for _ in range(20):
        query = {**params, "limit": 3, **({"cursor": cursor} if cursor else {})}
        response = client.get(SEARCH, params=query, headers=headers)
        assert response.status_code == 200, (params, response.text)
        body = response.json()["filtered"]
        ids.extend(item["id"] for item in body["items"])
        cursor = body["nextCursor"]
        if cursor is None:
            return ids
    raise AssertionError("paging never ended")


# --- Every field sorts, both ways, across pages -----------------------------------------------


@pytest.mark.parametrize("field", list(SPECS))
@pytest.mark.parametrize("direction", ["asc", "desc"])
def test_every_field_sorts_both_ways_across_pages(client, engine, vehicles, field, direction):
    spec = SPECS[field]
    ids = _pages(client, _headers(uuid.uuid4(), AccessRole.SALES), sort=f"{field}:{direction}")

    assert sorted(ids) == sorted(str(i) for i in vehicles), "every live record once, never a merged one"
    keys = [_key(spec, vehicles[uuid.UUID(i)], engine) for i in ids]
    present = [k for k in keys if k is not None]
    assert keys[: len(present)] == present, "the records without a value come last"
    descending = direction == "desc"
    present = [k.value if hasattr(k, "value") and not isinstance(k, bool) else k for k in present]
    sort_column = spec.sort_column if spec.sort_column is not None else spec.column
    if spec.api_name in _EQUIPMENT or is_plain_text_column(sort_column):
        assert present == text_sort_order(engine, present, descending=descending)
    else:
        assert present == sorted(present, reverse=descending)


def test_the_default_order_is_the_vehicle_number(client, vehicles):
    ids = _pages(client, _headers(uuid.uuid4(), AccessRole.SALES))
    numbers = [vehicles[uuid.UUID(i)].vehicle_number for i in ids]
    assert numbers == sorted(numbers)


# --- Every condition filters, the rows are the right ones -----------------------------------------


def _as_day(value):
    if isinstance(value, dt.datetime):
        return value.astimezone(ZURICH).date()
    return value


def _cases(spec, vehicles) -> list[tuple[str, str | None, object]]:
    kind = spec.value_type
    if spec.api_name in _EQUIPMENT:
        present = [value for vehicle in vehicles.values() for value in _values(spec, vehicle)]
    else:
        present = [v for v in (_key(spec, vehicle) for vehicle in vehicles.values()) if v is not None]
    cases = []
    for op in spec.allowed_operators:
        if kind == "text":
            word = present[0]
            needle = word[1:4] if op == "contains" else word.swapcase()
            cases.append((op, needle, needle))
        elif kind == "enum":
            codes = list(spec.enum_codes)
            cases.append((op, ",".join(codes[:2]) if op == "in" else codes[0], codes[:2] if op == "in" else codes[0]))
        elif kind == "number":
            ordered = sorted(present)
            mid = ordered[len(ordered) // 2]
            if op == "between":
                cases.append((op, f"{ordered[0]},{mid}", (ordered[0], mid)))
            else:
                cases.append((op, str(mid), mid))
        elif op in ("inTheLastDays", "moreThanDaysAgo"):
            cases.append((op, "30", 30))
        elif op in ("on", "before", "after"):
            day = _as_day(present[2])
            cases.append((op, day.isoformat(), day))
        else:
            cases.append((op, None, None))
    return cases


def _text_matches(op, expected, values: list[str]) -> bool:
    if op == "contains":
        return any(expected.lower() in value.lower() for value in values)
    same = any(value.lower() == expected.lower() for value in values)
    return same if op == "equals" else not same


def _matches(spec, op, expected, vehicle) -> bool:
    kind = spec.value_type
    if spec.api_name in _EQUIPMENT:
        return _text_matches(op, expected, _values(spec, vehicle))
    value = _key(spec, vehicle)
    if hasattr(value, "value") and kind == "enum":
        value = value.value
    if kind == "text":
        if value is None:
            return op == "notEquals"
        return _text_matches(op, expected, [value])
    if kind == "enum":
        if op == "in":
            return value in expected
        return value == expected if op == "is" else value != expected
    if kind == "number":
        if value is None:
            return False
        if op == "between":
            low, high = expected
            return low <= value <= high
        return {"equals": value == expected, "greaterThan": value > expected, "lessThan": value < expected,
                "atLeast": value >= expected, "atMost": value <= expected}[op]
    if value is None:
        return False
    day = _as_day(value)
    today = utcnow().astimezone(ZURICH).date()
    monday = today - dt.timedelta(days=today.weekday())
    checks = {
        "today": lambda: day == today,
        "thisWeek": lambda: monday <= day < monday + dt.timedelta(days=7),
        "thisMonth": lambda: (day.year, day.month) == (today.year, today.month),
        "thisYear": lambda: day.year == today.year,
        "inTheLastDays": lambda: today - dt.timedelta(days=expected) <= day <= today,
        "moreThanDaysAgo": lambda: day < today - dt.timedelta(days=expected),
        "on": lambda: day == expected,
        "before": lambda: day < expected,
        "after": lambda: day > expected,
    }
    return checks[op]()


@pytest.mark.parametrize("field", list(SPECS))
def test_every_condition_of_every_field_filters_to_the_right_rows(client, vehicles, field):
    spec = SPECS[field]
    headers = _headers(uuid.uuid4(), AccessRole.SALES)
    for op, wire, expected in _cases(spec, vehicles):
        predicate = f"{field}:{op}" + (f":{wire}" if wire is not None else "")
        response = client.get(SEARCH, params={"filter": predicate, "limit": 50}, headers=headers)
        assert response.status_code == 200, (predicate, response.text)
        page = response.json()["filtered"]
        got = {item["id"] for item in page["items"]}
        want = {str(vehicle_id) for vehicle_id, vehicle in vehicles.items() if _matches(spec, op, expected, vehicle)}
        assert got == want, predicate
        assert page["total"] == len(want), predicate


def test_predicates_and_the_search_text_are_anded(client, vehicles):
    headers = _headers(uuid.uuid4(), AccessRole.SALES)
    response = client.get(
        SEARCH,
        params=[("q", "WVWZZZ"), ("filter", "make:equals:audi"), ("filter", "mileage:atLeast:40000")],
        headers=headers,
    )
    want = {
        str(i) for i, vehicle in vehicles.items()
        if "WVWZZZ" in vehicle.vin and vehicle.make == "audi" and (_mileage(vehicle) or 0) >= 40000
    }
    assert want, "the case names at least one car"
    assert {item["id"] for item in response.json()["filtered"]["items"]} == want


def test_a_row_carries_every_column_it_names(client, vehicles):
    """The worked-out cells come with the page: make, model, variant, mileage, equipment."""

    first = next(v for v in vehicles.values() if v.vehicle_number == "F-1000")
    response = client.get(SEARCH, params={"filter": "vehicleNumber:equals:F-1000"}, headers=_headers(uuid.uuid4(), AccessRole.SALES))
    (item,) = response.json()["filtered"]["items"]
    assert item["make"] == first.make == "Škoda"
    assert item["model"] == "Octavia"
    assert item["variant"] == "2.0 TDI Style"
    assert item["mileage"] == 15000
    assert item["identifierKind"] == "vin"
    assert item["ausstattungCodes"] == ["B12", "a01"]
    assert item["providerAusstattung"] == {"de": "Leder", "fr": "Cuir"}


def test_a_text_filter_takes_wildcards_and_colons_literally(client, vehicles):
    headers = _headers(uuid.uuid4(), AccessRole.SALES)
    for field in ("make", "extras"):
        for value in ("%", "_", "a:b"):
            response = client.get(SEARCH, params={"filter": f"{field}:contains:{value}"}, headers=headers)
            assert response.status_code == 200 and response.json()["filtered"]["items"] == [], (field, value)


# --- 422 outside the registry ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("params", "reason"),
    [
        ({"filter": "plate:equals:ZH12345"}, "unknown_field"),
        ({"filter": "mileage:contains:5"}, "operator_not_allowed"),
        ({"filter": "mileage"}, "filter_malformed"),
        ({"filter": "mileage:atLeast:12'000"}, "invalid_filter_value"),
        ({"filter": "vehicleStatus:is:verkauft"}, "invalid_filter_value"),
        ({"filter": "firstRegistrationDate:on:15.11.2026"}, "invalid_filter_value"),
        ({"sort": "plate:asc"}, "unknown_field"),
        ({"sort": "mileage:up"}, "sort_malformed"),
    ],
)
def test_anything_outside_the_registry_is_422_with_its_reason(client, params, reason):
    response = client.get(SEARCH, params=params, headers=_headers(uuid.uuid4(), AccessRole.SALES))

    assert response.status_code == 422, response.text
    assert response.json()["error"]["details"]["reason"] == reason


def test_a_malformed_filter_is_422_even_when_the_search_resolves(client, vehicles):
    vin = next(iter(vehicles.values())).vin
    response = client.get(SEARCH, params={"q": vin, "filter": "plate:is:x"}, headers=_headers(uuid.uuid4(), AccessRole.SALES))
    assert response.status_code == 422, response.text


def test_a_cursor_from_another_sort_is_refused_not_a_500(client, vehicles):
    headers = _headers(uuid.uuid4(), AccessRole.SALES)
    first = client.get(SEARCH, params={"sort": "mileage:asc", "limit": 2}, headers=headers)
    cursor = first.json()["filtered"]["nextCursor"]
    assert cursor is not None

    replay = client.get(SEARCH, params={"sort": "make:asc", "limit": 2, "cursor": cursor}, headers=headers)
    assert replay.status_code == 400, replay.text
    assert replay.json()["error"]["details"]["reason"] == "cursor_invalid"
