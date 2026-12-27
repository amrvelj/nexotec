"""Names every context whose rows hold a configuration id, for Vehicle (KAN-633, ADR-131:
vehicle sits below them and names none). A composition root directly under app/, like
app.setting_registry.

- `CONFIGURATION_HOSTS` — every host's read-only `referenced_configuration_ids`: the daily purge
  of configurations no host ever took asks them all (`app/daily_job_registry.py`). The workshop
  (aftersales, KAN-862: an order or a stay naming a car before its VIN) is one. A new host
  (parts) adds its reader here, its `configuration_attached` fact, and the
  reconciliation check that its rows name no configuration vehicle has not stamped as taken.
- `HOSTS_FENCING_RECORD_WRITERS` — KAN-862 (Anto, 2026-12-02, «record only»): the hosts whose
  configurations a user who writes `record` configurations only (the role aftersales) may not
  write — Sales, Stock, Valuation. The workshop's own host is never among them
  (`vehicle/services/record_writer_fence.py`).
- `HOSTS_KEEPING_CAR_IDENTITY` — KAN-916 (ADR-242 (1), (4)): the hosts whose configurations' VIN and
  plate the configurator's PATCH does not write — the workshop (a car before its VIN: its plate stays,
  its VIN arrives through the workshop's «the VIN arrives»).
- `HOSTS_NAMING_STOCK_CARS` — KAN-955 (Anto, 2026-12-15): the host whose cars are named by their
  configuration and need brand and model — Stock. The configurator's PATCH empties neither.
- `HOSTS_JUDGING_A_TYPED_VIN` — KAN-1558 (Anto's ruling 5 on KAN-1263; ADR-NEW-1558): the host whose
  cars are held once — Stock. The configurator's PATCH asks it before it writes a changed VIN; it refuses one
  that another car the Betrieb holds carries.

Imported by app.main (the API) and app.daily_job_registry (the worker).
"""

from app.aftersales.public import referenced_configuration_ids as referenced_by_workshop_orders
from app.inventory.public import referenced_configuration_ids as referenced_by_stock_items
from app.inventory.public import refuse_configuration_vin_of_a_held_car
from app.sales.public import referenced_configuration_ids as referenced_by_offers_and_contracts
from app.valuation.public import referenced_configuration_ids as referenced_by_valuations

CONFIGURATION_HOSTS = (
    referenced_by_offers_and_contracts,
    referenced_by_stock_items,
    referenced_by_valuations,
    referenced_by_workshop_orders,
)

HOSTS_FENCING_RECORD_WRITERS = (
    referenced_by_offers_and_contracts,
    referenced_by_stock_items,
    referenced_by_valuations,
)

HOSTS_KEEPING_CAR_IDENTITY = (referenced_by_workshop_orders,)

HOSTS_NAMING_STOCK_CARS = (referenced_by_stock_items,)

HOSTS_JUDGING_A_TYPED_VIN = (refuse_configuration_vin_of_a_held_car,)


def register_configuration_hosts() -> None:
    from app.vehicle import public as vehicle

    vehicle.register_hosts_fencing_record_writers(HOSTS_FENCING_RECORD_WRITERS)
    vehicle.register_hosts_keeping_car_identity(HOSTS_KEEPING_CAR_IDENTITY)
    vehicle.register_hosts_naming_stock_cars(HOSTS_NAMING_STOCK_CARS)
    vehicle.register_hosts_judging_a_typed_vin(HOSTS_JUDGING_A_TYPED_VIN)


register_configuration_hosts()
