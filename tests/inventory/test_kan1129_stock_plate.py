"""KAN-1129 PR-4b (ADR-361; Anto, 2026-12-11: plates are shown wherever a car is): the Stock grid's
«Kontrollschild» column and the group stock row.

Each row carries its car's plate current on the Swiss day in the caller's group's register — the
newest of two, never an ended or a planned one, never another group's. The Stock grid sorts (both
ways, across pages) and filters by it like the Vehicles grid; Stock stores no plate and reads it
from `vehicle.public.current_plates` only (rules 2 and 3). The group row shows it, unsorted like
the Betrieb's name. Over HTTP, on Postgres."""

import datetime as dt
import json
import uuid

import pytest
from sqlalchemy import select

from app.core.audit_model import AuditEvent
from app.core.auth import AccessRole, create_access_token
from app.inventory.models.stock_item import StockItem, StockItemCondition
from app.inventory.schemas.stock_item import StockItemCreate
from app.inventory.services.stock_grid import STOCK_ITEM_COLUMNS, StockPlates, stock_item_columns
from app.inventory.services.stock_item import create_stock_item
from app.platform.organisation.models.dealership import DealerGroup
from tests.inventory.test_inventory_group_listing import _make_dealership
from tests.plate_support import seed_plate
from tests.stock_support import create_in_stock_item
from tests.swiss_day_support import FROZEN_INSTANT, freeze_swiss_clock

TODAY = FROZEN_INSTANT.date()
LIST = "/v1/inventory/stock-items"
GROUP_LIST = "/v1/inventory/groups/mine/stock-items"

# Each car's plates in our group's register: (plate, valid from, valid to) in days from today.
_PLATES: dict[str, list[tuple[str, int, int | None]]] = {
    "zurich": [("ZH 123456", -30, None)],
    "bern": [("AG 1", -400, -31), ("BE 45", -30, None)],  # an ended plate beside its current one
    "two": [("SO 7", -60, None), ("LU 88", -5, None)],  # two current: the newest shows
    "planned": [("VD 1", 1, None)],  # starts tomorrow: none yet
    "bare": [],
}
_SHOWN = {"zurich": "ZH 123456", "bern": "BE 45", "two": "LU 88", "planned": None, "bare": None, "pipeline": None}


@pytest.fixture(autouse=True)
def _the_swiss_day_stands_still(monkeypatch):
    assert freeze_swiss_clock(monkeypatch) == TODAY


@pytest.fixture
def stock(db_session):
    """Our Betrieb's cars (five with a record, one pipeline car without), a sister Betrieb's car,
    and another group's plate on our «planned» car that must never show."""

    group = DealerGroup(name="Plates everywhere", group_read_enabled=True)
    db_session.add(group)
    db_session.commit()
    own = _make_dealership(db_session, group, license_number="ZH-1")
    sister = _make_dealership(db_session, group, license_number="ZH-2")
    cars: dict[str, StockItem] = {}
    for n, (name, plates) in enumerate(_PLATES.items()):
        item = create_in_stock_item(
            db_session, tenant_id=own.id,
            data=StockItemCreate(vehicle_label=f"Car {name}", condition=StockItemCondition.USED, vin=f"WVWZZZ1KZAW{n:06d}"),
        )
        for plate, start, end in plates:
            seed_plate(
                db_session, vehicle_id=item.vehicle_id, group_id=group.id, plate=plate, recording_tenant_id=own.id,
                valid_from=TODAY + dt.timedelta(days=start),
                valid_to=None if end is None else TODAY + dt.timedelta(days=end),
            )
        cars[name] = item
    seed_plate(db_session, vehicle_id=cars["planned"].vehicle_id, group_id=uuid.uuid4(), plate="GE 999",
               valid_from=TODAY - dt.timedelta(days=10))
    cars["pipeline"] = create_stock_item(
        db_session, tenant_id=own.id, actor_id=None,
        data=StockItemCreate(vehicle_label="Car pipeline", condition=StockItemCondition.NEW),
    )
    theirs = create_in_stock_item(
        db_session, tenant_id=sister.id,
        data=StockItemCreate(vehicle_label="Sister car", condition=StockItemCondition.USED, vin="WVWZZZ1KZAW999999"),
    )
    seed_plate(db_session, vehicle_id=theirs.vehicle_id, group_id=group.id, plate="TG 5", recording_tenant_id=sister.id)
    db_session.commit()
    return group, own, cars, theirs


def _headers(group, betrieb) -> dict[str, str]:
    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=betrieb.id, group_id=group.id, roles=frozenset({AccessRole.INVENTORY}),
    )
    return {"Authorization": f"Bearer {token}"}


def _names(cars: dict[str, StockItem], body) -> list[str]:
    by_id = {str(item.id): name for name, item in cars.items()}
    return [by_id[row["id"]] for row in body["items"]]


def _pages(client, headers, cars, **params) -> list[str]:
    names: list[str] = []
    cursor = None
    for _ in range(20):
        response = client.get(LIST, params={**params, "limit": 2, **({"cursor": cursor} if cursor else {})}, headers=headers)
        assert response.status_code == 200, (params, response.text)
        names.extend(_names(cars, response.json()))
        cursor = response.json()["nextCursor"]
        if cursor is None:
            return names
    raise AssertionError("paging never ended")


def test_each_row_and_the_cars_own_read_carry_its_current_plate(client, stock):
    group, own, cars, _theirs = stock
    headers = _headers(group, own)

    body = client.get(LIST, params={"limit": 50}, headers=headers).json()

    assert {name: row["plate"] for name, row in zip(_names(cars, body), body["items"], strict=True)} == _SHOWN
    one = client.get(f"{LIST}/{cars['two'].id}", headers=headers)
    assert one.status_code == 200, one.text
    assert one.json()["plate"] == "LU 88"


@pytest.mark.parametrize("direction", ["asc", "desc"])
def test_the_plate_sorts_both_ways_across_pages_cars_without_one_last(client, stock, direction):
    group, own, cars, _theirs = stock

    names = _pages(client, _headers(group, own), cars, sort=f"plate:{direction}")

    plated = sorted((name for name, plate in _SHOWN.items() if plate), key=lambda n: _SHOWN[n], reverse=direction == "desc")
    assert names[: len(plated)] == plated
    assert sorted(names[len(plated):]) == sorted(name for name, plate in _SHOWN.items() if plate is None)


@pytest.mark.parametrize(
    ("predicate", "expected"),
    [
        ("plate:contains:h12", {"zurich"}),
        ("plate:equals:zh-123.456", {"zurich"}),
        ("plate:equals:SO 7", set()),  # the older of two current plates is not the one shown
        ("plate:notEquals:BE 45", {"zurich", "two", "planned", "bare", "pipeline"}),
        ("plate:in:" + json.dumps(["ZH 123456", "be45"]), {"zurich", "bern"}),
        ("plate:equals:GE 999", set()),  # another group's plate is never matched
        ("plate:equals:TG 5", set()),  # the sister Betrieb's car is not in this list
    ],
)
def test_the_plate_filters_in_any_spelling(client, stock, predicate, expected):
    group, own, cars, _theirs = stock

    response = client.get(LIST, params={"filter": predicate, "limit": 50}, headers=_headers(group, own))

    assert response.status_code == 200, response.text
    assert set(_names(cars, response.json())) == expected
    assert response.json()["total"] == len(expected)


def test_a_plate_sort_with_no_plate_in_the_list_pages_all_cars(client, db_session):
    group = DealerGroup(name="No plates", group_read_enabled=True)
    db_session.add(group)
    db_session.commit()
    own = _make_dealership(db_session, group, license_number="BE-1")
    ids = {
        str(create_in_stock_item(
            db_session, tenant_id=own.id,
            data=StockItemCreate(vehicle_label="Car", condition=StockItemCondition.USED, vin=f"WVWZZZ1KZAW10000{n}"),
        ).id)
        for n in range(3)
    }

    seen: list[str] = []
    cursor = None
    for _ in range(5):
        params = {"sort": "plate:asc", "limit": 2, **({"cursor": cursor} if cursor else {})}
        body = client.get(LIST, params=params, headers=_headers(group, own)).json()
        seen.extend(row["id"] for row in body["items"])
        cursor = body["nextCursor"]
        if cursor is None:
            break
    assert sorted(seen) == sorted(ids)


def test_the_schema_serves_the_plate_as_a_column_that_sorts_and_filters(client, stock):
    group, own, _cars, _theirs = stock

    fields = {f["field"]: f for f in client.get(f"{LIST}/grid-schema", headers=_headers(group, own)).json()["fields"]}

    assert fields["plate"]["type"] == "text"
    # KAN-1205: no longer in the default set; the list shows it by itself as the width allows.
    assert fields["plate"]["sortable"] is True and fields["plate"]["defaultVisible"] is False
    assert fields["plate"]["labelKey"] == "stockList.columns.plate"
    assert set(fields["plate"]["operators"]) == {"contains", "equals", "notEquals"}


def test_the_schemas_plate_entry_refuses_to_run_unbound():
    """`STOCK_ITEM_COLUMNS`' plate reads no plates: the list binds it per request
    (`stock_item_columns`), so an unbound filter is a programming error, never an empty match."""

    (spec,) = (spec for spec in STOCK_ITEM_COLUMNS if spec.api_name == "plate")
    with pytest.raises(AssertionError):
        spec.filter_builder("equals", "ZH 1")
    bound = stock_item_columns(StockPlates(by_vehicle={}, table=None, column=spec.sort_column, on_postgres=True))
    (bound_spec,) = (s for s in bound if s.api_name == "plate")
    assert bound_spec.filter_builder is not None
    bound_spec.filter_builder("equals", "ZH 1")


def test_the_group_row_carries_each_cars_plate_and_reads_write_no_audit_row(client, db_session, stock):
    group, own, cars, theirs = stock

    response = client.get(GROUP_LIST, params={"limit": 50}, headers=_headers(group, own))

    assert response.status_code == 200, response.text
    plates = {row["id"]: row["plate"] for row in response.json()["items"]}
    assert plates[str(theirs.id)] == "TG 5"
    assert {name: plates[str(item.id)] for name, item in cars.items()} == _SHOWN
    db_session.expire_all()
    assert db_session.scalars(select(AuditEvent).where(AuditEvent.entity_type == "vehicle_plate_history")).all() == []


def test_the_group_row_does_not_sort_by_the_plate(client, stock):
    group, own, _cars, _theirs = stock

    response = client.get(GROUP_LIST, params={"sort": "plate:asc"}, headers=_headers(group, own))

    assert response.status_code == 422, response.text
