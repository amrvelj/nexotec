"""KAN-1287 (ADR-377 (2)) — «Nur leere» on the Vehicles list's «Kilometerstand» (`mileage`, the latest
odometer reading, kept on the list's row): a car without a reading has none, and IS NULL finds it. Over
HTTP, on Postgres."""

from sqlalchemy.orm import aliased

from app.core.auth import AccessRole
from app.core.list_query import IS_EMPTY, by_name, grid_schema
from app.vehicle.models.group_vehicle import GroupVehicle
from app.vehicle.services.vehicle_grid import VEHICLE_COLUMNS, vehicle_columns
from tests.cross_context.test_grid_exclusion_filters import _headers
from tests.vehicle.test_kan461_vehicle_grid import SEARCH, TENANT, _mileage, vehicles  # noqa: F401


def test_mileage_offers_nur_leere_bound_or_not():
    assert IS_EMPTY in by_name(VEHICLE_COLUMNS)["mileage"].allowed_operators
    assert IS_EMPTY in by_name(vehicle_columns(aliased(GroupVehicle)))["mileage"].allowed_operators
    # Served since UIR-01 PR 3e (KAN-1204), when the kit's editor offers it.
    assert IS_EMPTY in next(f for f in grid_schema(VEHICLE_COLUMNS).fields if f.field == "mileage").operators


def test_nur_leere_finds_the_cars_without_a_reading(client, vehicles):  # noqa: F811
    response = client.get(SEARCH, params={"filter": "mileage:isEmpty", "limit": 50},
                          headers=_headers(TENANT, AccessRole.SALES))
    assert response.status_code == 200, response.text
    got = {item["id"] for item in response.json()["filtered"]["items"]}
    want = {str(vehicle_id) for vehicle_id, vehicle in vehicles.items() if _mileage(vehicle) is None}
    assert want and len(want) < len(vehicles)  # the fixture has cars with and without a reading
    assert got == want
