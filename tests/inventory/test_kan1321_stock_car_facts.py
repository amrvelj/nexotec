"""KAN-1321 (UIR-02 follow-up; Anto, 22.12.2026, KAN-1205; «PS» ruled 24.12.2026): «Treibstoff»,
«Getriebe» and «PS» as Stock list columns, in the default set after «Kilometerstand».

Stock holds none of the three: each row, the car's own read, the list's sort and filter and the key
figures take them from Vehicle (`vehicle.public.stock_list_facts`, plain values; rules 2 and 3) — from
the car's configuration, else from its vehicle record's catalogue variant. «PS» is the system power
where the car has one, else the engine's. Over HTTP, on Postgres."""

import uuid

import pytest

from app.core.auth import AccessRole, create_access_token
from app.inventory.models.stock_item import StockItem, StockItemCondition
from app.inventory.schemas.stock_item import StockItemCreate
from app.inventory.services.stock_item import create_stock_item
from app.platform.organisation.models.dealership import DealerGroup
from app.vehicle.models.catalogue import Brand, ModelGroup, ModelVariant
from app.vehicle.models.configuration import VehicleConfiguration
from app.vehicle.models.vehicle_mdm import VehicleMdm
from app.vehicle.public import stock_list_facts
from tests.configuration_test_support import listing_configuration_id
from tests.inventory.test_inventory_group_listing import _make_dealership
from tests.stock_support import create_in_stock_item

LIST = "/v1/inventory/stock-items"

# A car configured: (fuel, gearbox, engine PS, system PS).
_CONFIGURED: dict[str, tuple[str | None, str | None, int | None, int | None]] = {
    "phev": ("plugin_hybrid", "automatic", 150, 204),  # the system power shows, never the engine's
    "diesel": ("diesel", "manual", 150, None),
    "petrol": ("petrol", "automatic", 110, None),
    "bare": (None, None, None, None),  # a configuration that says nothing of the three
}
# What each row shows: (fuelType, transmission, powerPs).
_SHOWN: dict[str, tuple[str | None, str | None, int | None]] = {
    "phev": ("plugin_hybrid", "automatic", 204),
    "diesel": ("diesel", "manual", 150),
    "petrol": ("petrol", "automatic", 110),
    "bare": (None, None, None),
    "record": ("electric", "automatic", 300),  # no configuration: the record's catalogue variant
    "unmatched": (None, None, None),  # no configuration, a record matched to no variant
    # A bought car with both: fact by fact, the configuration's, else the record's variant's.
    "both": ("electric", "manual", 90),
}
_FIELD = {"fuelType": 0, "transmission": 1, "powerPs": 2}


def _configuration(db, tenant_id: uuid.UUID, facts: tuple[str | None, str | None, int | None, int | None]):
    configuration_id = listing_configuration_id(db, tenant_id)
    config = db.get(VehicleConfiguration, configuration_id)
    config.fuel_type, config.transmission, config.ps, config.total_ps = facts
    db.commit()
    return configuration_id


def _variant(db) -> ModelVariant:
    brand = Brand(code=f"b-{uuid.uuid4().hex[:6]}", display_name="Tesla")
    db.add(brand)
    db.flush()
    group = ModelGroup(brand_id=brand.id, name="Model 3")
    db.add(group)
    db.flush()
    variant = ModelVariant(
        model_group_id=group.id, name="Long Range", model_year_from=2022, vehicle_kind="passenger_car",
        fuel_type="electric", transmission="automatic", ps=None, total_ps=300,
    )
    db.add(variant)
    db.commit()
    return variant


@pytest.fixture
def stock(db_session):
    """Our Betrieb's seven cars, and a sister Betrieb's diesel that never shows."""

    group = DealerGroup(name="Facts", group_read_enabled=True)
    db_session.add(group)
    db_session.commit()
    own = _make_dealership(db_session, group, license_number="ZH-1")
    sister = _make_dealership(db_session, group, license_number="ZH-2")
    cars: dict[str, StockItem] = {}
    for name, facts in _CONFIGURED.items():
        cars[name] = create_stock_item(
            db_session, tenant_id=own.id, actor_id=None,
            data=StockItemCreate(
                vehicle_label=f"Car {name}", condition=StockItemCondition.NEW,
                configuration_id=_configuration(db_session, own.id, facts),
            ),
        )
    for n, name in enumerate(("record", "unmatched")):
        cars[name] = create_in_stock_item(
            db_session, tenant_id=own.id,
            data=StockItemCreate(vehicle_label=f"Car {name}", condition=StockItemCondition.USED, vin=f"WVWZZZ1KZAW{n:06d}"),
        )
    db_session.get(VehicleMdm, cars["record"].vehicle_id).catalogue_variant_id = _variant(db_session).id
    cars["both"] = create_in_stock_item(
        db_session, tenant_id=own.id,
        data=StockItemCreate(
            vehicle_label="Car both", condition=StockItemCondition.USED, vin="WVWZZZ1KZAW000009",
            configuration_id=_configuration(db_session, own.id, (None, "manual", 90, None)),
        ),
    )
    db_session.get(VehicleMdm, cars["both"].vehicle_id).catalogue_variant_id = _variant(db_session).id
    theirs = create_stock_item(
        db_session, tenant_id=sister.id, actor_id=None,
        data=StockItemCreate(
            vehicle_label="Sister car", condition=StockItemCondition.NEW,
            configuration_id=_configuration(db_session, sister.id, ("diesel", "manual", 90, None)),
        ),
    )
    db_session.commit()
    return group, own, sister, cars, theirs


def _headers(group, betrieb) -> dict[str, str]:
    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=betrieb.id, group_id=group.id, roles=frozenset({AccessRole.INVENTORY}),
    )
    return {"Authorization": f"Bearer {token}"}


def _names(cars: dict[str, StockItem], body) -> list[str]:
    by_id = {str(item.id): name for name, item in cars.items()}
    return [by_id[row["id"]] for row in body["items"]]


def _listed(client, headers, cars, **params) -> list[str]:
    response = client.get(LIST, params={"limit": 50, **params}, headers=headers)
    assert response.status_code == 200, (params, response.text)
    return _names(cars, response.json())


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


def test_each_row_and_the_cars_own_read_carry_its_facts(client, stock):
    group, own, _sister, cars, _theirs = stock
    headers = _headers(group, own)

    body = client.get(LIST, params={"limit": 50}, headers=headers).json()

    shown = {
        name: (row["fuelType"], row["transmission"], row["powerPs"])
        for name, row in zip(_names(cars, body), body["items"], strict=True)
    }
    assert shown == _SHOWN
    one = client.get(f"{LIST}/{cars['phev'].id}", headers=headers)
    assert one.status_code == 200, one.text
    assert (one.json()["fuelType"], one.json()["transmission"], one.json()["powerPs"]) == _SHOWN["phev"]


def test_the_three_are_default_columns_of_the_served_schema(client, stock):
    group, own, *_ = stock

    fields = {
        f["field"]: f for f in client.get(f"{LIST}/grid-schema", headers=_headers(group, own)).json()["fields"]
    }

    for name in _FIELD:
        assert fields[name]["defaultVisible"] is True and fields[name]["sortable"] is True
    # A code: no «enthält» (nobody sees the code); a text's set is not served yet (`NOT_YET_SERVED`).
    assert fields["fuelType"]["operators"] == ["equals", "notEquals", "isEmpty"]
    assert fields["transmission"]["operators"] == ["equals", "notEquals", "isEmpty"]
    assert "isEmpty" in fields["powerPs"]["operators"] and "between" in fields["powerPs"]["operators"]


@pytest.mark.parametrize("field", list(_FIELD))
@pytest.mark.parametrize("direction", ["asc", "desc"])
def test_each_fact_sorts_both_ways_across_pages(client, stock, field, direction):
    group, own, _sister, cars, _theirs = stock
    index = _FIELD[field]

    names = _pages(client, _headers(group, own), cars, sort=f"{field}:{direction},stockNumber:asc")

    assert sorted(names) == sorted(_SHOWN), "every car once, across pages"
    values = [_SHOWN[name][index] for name in names]
    known = [v for v in values if v is not None]
    assert known == sorted(known, reverse=direction == "desc")
    # The cars Vehicle knows nothing for stay together at one end.
    blanks = [i for i, v in enumerate(values) if v is None]
    assert blanks == list(range(blanks[0], blanks[0] + len(blanks)))
    assert blanks[0] == 0 or blanks[-1] == len(values) - 1


@pytest.mark.parametrize(
    ("condition", "expected"),
    [
        ("fuelType:equals:diesel", {"diesel"}),
        ("fuelType:notEquals:diesel", {"phev", "petrol", "bare", "record", "unmatched", "both"}),
        ("fuelType:equals:electric", {"record", "both"}),
        ("fuelType:isEmpty", {"bare", "unmatched"}),
        ("transmission:equals:automatic", {"phev", "petrol", "record"}),
        ("transmission:equals:manual", {"diesel", "both"}),
        ("transmission:isEmpty", {"bare", "unmatched"}),
        ("powerPs:atLeast:200", {"phev", "record"}),
        ("powerPs:between:100,160", {"diesel", "petrol"}),
        ("powerPs:equals:204", {"phev"}),
        ("powerPs:isEmpty", {"bare", "unmatched"}),
    ],
)
def test_each_condition_filters_by_vehicles_values(client, stock, condition, expected):
    group, own, _sister, cars, _theirs = stock

    assert set(_listed(client, _headers(group, own), cars, filter=condition)) == expected


def test_a_condition_the_column_does_not_take_is_refused(client, stock):
    group, own, *_ = stock

    for condition in ("fuelType:contains:dies", 'fuelType:in:["diesel"]'):
        response = client.get(LIST, params={"filter": condition}, headers=_headers(group, own))
        assert response.status_code == 422, (condition, response.text)


def test_a_filter_and_a_sort_together_page_with_the_cursor(client, stock):
    group, own, _sister, cars, _theirs = stock

    names = _pages(client, _headers(group, own), cars, filter="transmission:equals:automatic", sort="powerPs:desc")

    assert names == ["record", "phev", "petrol"]


def test_the_key_figures_take_the_same_filter(client, stock):
    group, own, *_ = stock

    response = client.get(f"{LIST}/figures", params={"filter": "fuelType:equals:diesel"}, headers=_headers(group, own))

    assert response.status_code == 200, response.text
    assert response.json()["vehicles"] == 1


def test_the_sister_betriebs_car_is_neither_listed_nor_read_for_us(client, db_session, stock):
    group, own, sister, _cars, theirs = stock

    assert "Sister car" not in [
        row["vehicleLabel"]
        for row in client.get(LIST, params={"filter": "fuelType:equals:diesel"}, headers=_headers(group, own)).json()["items"]
    ]
    # Vehicle reads a configuration only in the Betrieb that asks (rule 7).
    facts = stock_list_facts(db_session, tenant_id=own.id, configuration_ids=[theirs.configuration_id], vehicle_ids=[])
    assert facts.by_configuration == {}
    theirs_read = stock_list_facts(
        db_session, tenant_id=sister.id, configuration_ids=[theirs.configuration_id], vehicle_ids=[]
    )
    assert theirs_read.by_configuration[theirs.configuration_id].fuel_type == "diesel"


def test_a_list_with_no_known_facts_still_sorts_and_filters(client, db_session):
    group = DealerGroup(name="Nothing known", group_read_enabled=True)
    db_session.add(group)
    db_session.commit()
    own = _make_dealership(db_session, group, license_number="ZH-9")
    item = create_in_stock_item(
        db_session, tenant_id=own.id,
        data=StockItemCreate(vehicle_label="Old car", condition=StockItemCondition.USED, vin="WVWZZZ1KZAW777777"),
    )
    db_session.commit()
    headers = _headers(group, own)

    for params in ({"sort": "powerPs:asc"}, {"filter": "fuelType:isEmpty"}, {"filter": "fuelType:equals:diesel"}):
        response = client.get(LIST, params=params, headers=headers)
        assert response.status_code == 200, (params, response.text)
    assert [row["id"] for row in client.get(LIST, params={"filter": "fuelType:isEmpty"}, headers=headers).json()["items"]] == [
        str(item.id)
    ]
