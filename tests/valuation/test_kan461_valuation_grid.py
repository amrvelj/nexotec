"""KAN-461 PR-4a (ADR-179, FR-UI-01, ADR-060): the valuation list on the list-query layer.

Every persisted fact of a valuation is a column or excluded with its reason; every column sorts
both ways across pages and filters with the right rows; the derived status (ADR-066) sorts in the
order a valuation passes it and filters as `derive_status` reads it; the plate typed on the
valuation is a default column that sorts in byte order and filters in any spelling (Anto,
2026-12-15); anything outside the registry is 422; another Betrieb's valuation never shows (ADR-029)."""

import datetime as dt
import re
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import inspect, update

from app.core.auth import AccessRole, create_access_token
from app.core.base import utcnow
from app.core.text_collation import is_plain_text_column
from app.valuation.models.valuation import Valuation
from app.valuation.schemas.valuation import ValuationRead
from app.valuation.services.valuation import derive_status
from app.valuation.services.valuation_grid import VALUATION_COLUMNS, VALUATION_EXCLUDED_COLUMNS
from tests.text_sort_support import text_sort_order
from tests.token_support import dealer_group_of
from tests.vin_support import unique_vin

SPECS = {spec.api_name: spec for spec in VALUATION_COLUMNS}
LIST = "/v1/valuations"


def _headers(tenant_id: uuid.UUID) -> dict[str, str]:
    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=tenant_id, group_id=dealer_group_of(str(tenant_id)),
        roles=frozenset({AccessRole.SALES}),
    )
    return {"Authorization": f"Bearer {token}"}


# make, model, trim, mileage, offer, provider figure, note, first registration
_CARS = [
    ("Volvo", "XC60", "Momentum", 81000, "12500.00", "13000.00", "Kratzer hinten", dt.date(2019, 4, 1)),
    ("Audi", "A4", None, 5000, "31000.00", None, None, dt.date(2024, 1, 15)),
    ("Škoda", "Octavia", "Style", 142000, "4800.00", "5200.00", "Zahnriemen fällig", dt.date(2015, 9, 30)),
    ("audi", "Q5", "Sport", None, "27500.00", None, "Garagenwagen", None),
    (None, None, None, 60000, "900.00", None, None, dt.date(2012, 6, 1)),  # names its car by the VIN only
]
# The plate typed on each valuation (none on the fourth). The third is stored as typed before
# KAN-948 normalised the spelling, so the filter must find «BE 45 678» in it too.
_PLATES = ["ZH 348117", "ZH 12", "BE 45678", None, "SG 7710"]
_STORED_AS_TYPED = {2: "be-45.678"}


@pytest.fixture
def valuations(client, db_session):
    """Five valuations of one Betrieb, one in each status and with gaps, and one of another Betrieb."""
    tenant = uuid.uuid4()
    headers = _headers(tenant)
    made: list[uuid.UUID] = []
    for (make, model, trim, mileage, offer, provider, note, first_reg), plate in zip(_CARS, _PLATES, strict=True):
        body = {"vehiclePlate": plate,
            "vin": unique_vin(), "vehicleMake": make, "vehicleModel": model, "vehicleTrim": trim,
            "mileage": mileage, "finalOffer": offer, "source": "manual", "providerValue": provider,
            "note": note, "vehicleFirstRegistration": first_reg.isoformat() if first_reg else None,
            "validForDays": 30,
        }
        if make is None:  # a car named by its VIN alone: the schema asks make and model of a typed car
            body.update(vehicleMake="Fiat", vehicleModel="Panda")
        response = client.post(LIST, json={k: v for k, v in body.items() if v is not None}, headers=headers)
        assert response.status_code == 201, response.text
        made.append(uuid.UUID(response.json()["id"]))
    now = utcnow()
    # One of each status: valid (0, 1), expired (2), used (3), draft (4) - and the VIN-only car.
    db_session.execute(update(Valuation).where(Valuation.id == made[2]).values(
        valid_until=now - dt.timedelta(days=3), is_draft=False))
    db_session.execute(update(Valuation).where(Valuation.id == made[3]).values(used_at=now - dt.timedelta(days=1)))
    db_session.execute(update(Valuation).where(Valuation.id == made[4]).values(
        is_draft=True, vehicle_make=None, vehicle_model=None, vehicle_trim=None))
    db_session.execute(update(Valuation).where(Valuation.id.in_(made[:2])).values(is_draft=False))
    for index, typed in _STORED_AS_TYPED.items():
        db_session.execute(update(Valuation).where(Valuation.id == made[index]).values(vehicle_plate=typed))
    db_session.commit()
    other = client.post(LIST, json={"vin": unique_vin(), "vehicleMake": "Audi", "vehicleModel": "A4",
                                    "vehiclePlate": "ZH 348117", "finalOffer": "1.00", "source": "manual"},
                        headers=_headers(uuid.uuid4()))
    assert other.status_code == 201, other.text
    rows = {row.id: row for row in db_session.query(Valuation).filter(Valuation.id.in_(made))}
    for row in rows.values():
        db_session.refresh(row)
    return headers, rows


def _value(spec, row: Valuation):
    if spec.api_name == "vehicle":
        return " ".join(p for p in (row.vehicle_make, row.vehicle_model, row.vehicle_trim) if p) or row.vehicle_vin
    if spec.api_name == "status":
        return derive_status(row)
    if spec.api_name == "vehiclePlate":  # sorts as one spelling: «be-45.678» is «BE45678»
        return re.sub(r"[\s.\-]", "", row.vehicle_plate.upper()) if row.vehicle_plate else None
    value = getattr(row, spec.column.key)
    return value.value if hasattr(value, "value") and not isinstance(value, (bool, Decimal)) else value


def _pages(client, headers, **params) -> list[uuid.UUID]:
    ids: list[uuid.UUID] = []
    cursor = None
    for _ in range(20):
        query = {**params, "limit": 2, **({"cursor": cursor} if cursor else {})}
        response = client.get(LIST, params=query, headers=headers)
        assert response.status_code == 200, (params, response.text)
        body = response.json()
        ids.extend(uuid.UUID(item["id"]) for item in body["items"])
        cursor = body["nextCursor"]
        if cursor is None:
            return ids
    raise AssertionError("paging never ended")


# --- The registry is held to the model and the row -----------------------------------------------


def test_every_persisted_column_is_a_grid_column_or_excluded_with_a_reason():
    persisted = {c.key for c in inspect(Valuation).columns if getattr(c, "table", None) is not None
                 and c.table.name == "valuation"}
    registered = {getattr(spec.column, "key", None) for spec in VALUATION_COLUMNS} & persisted
    excluded = set(VALUATION_EXCLUDED_COLUMNS)

    assert registered & excluded == set()
    assert persisted - registered - excluded == set(), "decide: a grid column, or excluded with its reason"
    assert excluded - persisted == set(), "an exclusion names no column of the valuation"
    assert all(reason.strip() for reason in VALUATION_EXCLUDED_COLUMNS.values())


def test_every_grid_column_is_on_the_list_row():
    row_fields = {field.alias or name for name, field in ValuationRead.model_fields.items()}
    camel = {"".join(w.capitalize() if i else w for i, w in enumerate(n.split("_"))) for n in row_fields}
    for spec in VALUATION_COLUMNS:
        # «Fahrzeug» is the row's make, model and trim, else its VIN - all on the row.
        needed = {"vehicleMake", "vehicleModel", "vehicleTrim", "vehicleVin"} if spec.api_name == "vehicle" else {spec.api_name}
        assert needed <= camel, spec.api_name


def test_the_served_schema_lists_every_column_and_the_default_set(client):
    response = client.get(f"{LIST}/grid-schema", headers=_headers(uuid.uuid4()))
    assert response.status_code == 200, response.text
    fields = {f["field"]: f for f in response.json()["fields"]}
    assert list(fields) == [spec.api_name for spec in VALUATION_COLUMNS]
    assert all(f["sortable"] for f in fields.values()), "FR-UI-01: every column sorts"
    # The list's documented columns, as before: the rest one click away (ADR-060).
    # Anto, 2026-12-15 (KAN-461): the plate is shown by default, beside the car.
    assert [name for name, f in fields.items() if f["defaultVisible"]] == [
        "valuationNumber", "vehicle", "vehiclePlate", "contactLabel", "mileage", "finalOffer", "source", "status",
        "validUntil",
    ]
    assert [o["value"] for o in fields["status"]["options"]] == ["draft", "valid", "expired", "used"]
    assert fields["status"]["options"][0]["labelKey"] == "valuationEnums.status.draft"
    assert fields["vehiclePlate"]["labelKey"] == "valuationsList.columns.plate"
    assert fields["vehiclePlate"]["sortable"]


# --- Every field sorts, both ways, across pages --------------------------------------------------


@pytest.mark.parametrize("field", list(SPECS))
@pytest.mark.parametrize("direction", ["asc", "desc"])
def test_every_field_sorts_both_ways_across_pages(client, engine, valuations, field, direction):
    headers, rows = valuations
    spec = SPECS[field]
    ids = _pages(client, headers, sort=f"{field}:{direction}")

    assert sorted(ids) == sorted(rows), "every valuation of the Betrieb once, none of another"
    keys = [_value(spec, rows[i]) for i in ids]
    present = [k for k in keys if k is not None]
    assert keys[: len(present)] == present, "the valuations without a value come last"
    descending = direction == "desc"
    if field == "status":  # the order a valuation passes the status
        rank = {"draft": 1, "valid": 2, "expired": 3, "used": 4}
        assert [rank[k] for k in present] == sorted((rank[k] for k in present), reverse=descending)
    elif is_plain_text_column(spec.column) or field == "vehicle":
        assert present == text_sort_order(engine, present, descending=descending)
    else:
        assert present == sorted(present, reverse=descending)


def test_the_default_order_is_the_newest_first(client, valuations):
    headers, rows = valuations
    ids = _pages(client, headers)
    assert [rows[i].created_at for i in ids] == sorted((r.created_at for r in rows.values()), reverse=True)


# --- Filters ------------------------------------------------------------------------------------


def _filtered(client, headers, *predicates: str) -> set[uuid.UUID]:
    response = client.get(LIST, params={"filter": list(predicates), "limit": 50}, headers=headers)
    assert response.status_code == 200, response.text
    return {uuid.UUID(item["id"]) for item in response.json()["items"]}


@pytest.mark.parametrize("status", ["draft", "valid", "expired", "used"])
def test_the_status_filters_as_it_is_derived(client, valuations, status):
    headers, rows = valuations
    expected = {i for i, row in rows.items() if derive_status(row) == status}
    assert expected, status
    assert _filtered(client, headers, f"status:is:{status}") == expected
    assert _filtered(client, headers, f"status:isNot:{status}") == set(rows) - expected


def test_the_status_read_on_the_row_is_the_one_the_list_filters(client, valuations):
    headers, _rows = valuations
    for status in ("draft", "valid", "expired", "used"):
        response = client.get(LIST, params={"filter": f"status:is:{status}"}, headers=headers)
        assert {item["status"] for item in response.json()["items"]} == {status}


@pytest.mark.parametrize(
    ("predicate", "pick"),
    [
        ("vehicle:contains:octa", lambda r: r.vehicle_model == "Octavia"),
        ("vehicle:equals:audi a4", lambda r: (r.vehicle_make, r.vehicle_model) == ("Audi", "A4")),
        ("vehicleMake:equals:AUDI", lambda r: (r.vehicle_make or "").lower() == "audi"),
        ("vehicleTrim:notEquals:Sport", lambda r: r.vehicle_trim != "Sport"),
        ("mileage:atLeast:60000", lambda r: r.mileage is not None and r.mileage >= 60000),
        ("mileage:between:5000,81000", lambda r: r.mileage is not None and 5000 <= r.mileage <= 81000),
        ("finalOffer:greaterThan:12500.00", lambda r: r.final_offer > Decimal("12500.00")),
        ("providerValue:lessThan:6000.00", lambda r: r.provider_value is not None and r.provider_value < 6000),
        ("note:contains:fällig", lambda r: r.note is not None and "fällig" in r.note),
        ("source:is:manual", lambda r: True),
        ("vehicleFirstRegistration:before:2016-01-01",
         lambda r: r.vehicle_first_registration is not None and r.vehicle_first_registration < dt.date(2016, 1, 1)),
        ("validUntil:before:2000-01-01", lambda r: False),
        ("usedAt:inTheLastDays:7", lambda r: r.used_at is not None),
        ("createdAt:today", lambda r: True),
    ],
)
def test_a_filter_returns_exactly_the_matching_valuations(client, valuations, predicate, pick):
    headers, rows = valuations
    assert _filtered(client, headers, predicate) == {i for i, r in rows.items() if pick(r)}, predicate


@pytest.mark.parametrize(
    ("predicate", "plates"),
    [
        ("vehiclePlate:equals:ZH 348117", {"ZH 348117"}),
        ("vehiclePlate:equals:zh348117", {"ZH 348117"}),
        ("vehiclePlate:equals:ZH-348.117", {"ZH 348117"}),
        ("vehiclePlate:equals:BE 45678", {"be-45.678"}),  # stored as typed, before KAN-948
        ("vehiclePlate:contains:45 6", {"be-45.678"}),
        ("vehiclePlate:contains:zh", {"ZH 348117", "ZH 12"}),
        ("vehiclePlate:contains:5%", set()),  # a wildcard is a character, not a pattern
        ("vehiclePlate:notEquals:ZH 12", {"ZH 348117", "be-45.678", None, "SG 7710"}),
    ],
)
def test_the_plate_filters_in_any_spelling(client, valuations, predicate, plates):
    """Anto, 2026-12-15 (KAN-461): the plate typed on the valuation filters as the search box finds
    it (KAN-1111) - without spaces, dots, dashes or case; «ist nicht gleich» keeps the valuations
    naming no plate (ADR-102). Another Betrieb's «ZH 348117» never shows."""

    headers, rows = valuations
    assert {rows[i].vehicle_plate for i in _filtered(client, headers, predicate)} == plates


def test_the_row_carries_the_plate_as_stored(client, valuations):
    headers, rows = valuations
    response = client.get(LIST, params={"sort": "vehiclePlate:asc", "limit": 50}, headers=headers)
    assert response.status_code == 200, response.text
    assert {uuid.UUID(i["id"]): i["vehiclePlate"] for i in response.json()["items"]} == {
        i: r.vehicle_plate for i, r in rows.items()}


def test_every_field_takes_every_condition_its_type_allows(client, valuations):
    headers, _rows = valuations
    samples = {"text": "a", "number": "1", "money": "1.00", "date": "2026-01-01", "boolean": "true"}
    for spec in VALUATION_COLUMNS:
        for op in spec.allowed_operators:
            if op in ("today", "thisWeek", "thisMonth", "thisYear"):
                predicate = f"{spec.api_name}:{op}"
            elif op in ("inTheLastDays", "moreThanDaysAgo"):
                predicate = f"{spec.api_name}:{op}:7"
            elif op == "isEmpty":
                predicate = f"{spec.api_name}:{op}"
            elif op == "in" and spec.value_type == "text":
                # KAN-1204 (ADR-377): a text set is a JSON array; a value may hold a comma.
                predicate = f'{spec.api_name}:{op}:["a", "b, c"]'
            elif op == "between":
                bounds = "2026-01-01,2026-02-01" if spec.value_type in ("date", "datetime") else "1,2"
                predicate = f"{spec.api_name}:{op}:{bounds}"
            elif spec.value_type == "enum":
                predicate = f"{spec.api_name}:{op}:{spec.enum_codes[0]}"
            else:
                predicate = f"{spec.api_name}:{op}:{samples.get(spec.value_type, '2026-01-01')}"
            response = client.get(LIST, params={"filter": predicate}, headers=headers)
            assert response.status_code == 200, (predicate, response.text)


def test_a_filter_is_anded_with_the_chip_and_the_search(client, valuations):
    headers, rows = valuations
    response = client.get(LIST, params={"chip": "valid", "q": "audi", "filter": "mileage:lessThan:10000"},
                          headers=headers)
    assert {uuid.UUID(i["id"]) for i in response.json()["items"]} == {
        i for i, r in rows.items() if derive_status(r) == "valid" and r.vehicle_model == "A4"}


@pytest.mark.parametrize(
    ("params", "reason"),
    [
        ({"filter": "kontrollschild:equals:ZH 1"}, "unknown_field"),
        ({"filter": "vehiclePlate:is:ZH 1"}, "operator_not_allowed"),
        ({"filter": "status:contains:val"}, "operator_not_allowed"),
        ({"filter": "status:is:superseded"}, "invalid_filter_value"),
        ({"filter": "mileage"}, "filter_malformed"),
        ({"sort": "kontrollschild:asc"}, "unknown_field"),
    ],
)
def test_anything_outside_the_registry_is_422(client, valuations, params, reason):
    headers, _rows = valuations
    response = client.get(LIST, params=params, headers=headers)
    assert response.status_code == 422, response.text
    assert response.json()["error"]["details"]["reason"] == reason


def test_a_cursor_from_another_sort_is_refused_not_a_500(client, valuations):
    headers, _rows = valuations
    first = client.get(LIST, params={"sort": "status:asc", "limit": 2}, headers=headers)
    cursor = first.json()["nextCursor"]
    assert cursor
    replay = client.get(LIST, params={"sort": "vehicle:asc", "limit": 2, "cursor": cursor}, headers=headers)
    assert replay.status_code == 400, replay.text
