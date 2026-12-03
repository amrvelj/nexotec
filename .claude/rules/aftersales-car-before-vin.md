---
paths:
  - "app/aftersales/services/car_before_vin.py"
  - "app/aftersales/services/configuration_reference.py"
  - "alembic/versions/aftersales/ecc782a5d064_kan862_car_before_its_vin.py"
  - "tests/aftersales/test_kan862_*.py"
  - "app/aftersales/services/vin_arrival.py"
---

# Aftersales: a car before its VIN (KAN-862; ADR-242, ruling 185)

- **The car is one of two** (ADR-242 (2)): `service_order` and `service_stay` name its record (`vehicle_id`) or,
  before its VIN, the configuration in mode `record` that identifies it (`vehicle_configuration_id`, three-column
  pattern with the existing label pair) — a CHECK each (`ck_*_names_a_car`), never both
  (422 `service_order_car_twice`). In code the pair is `CarRef` / `car_of(row)` (`services/service_order.py`);
  «VIN fehlt» is `vehicle_id IS NULL`, read as `ServiceOrder.vin_missing` (D1's column and filter
  `vinMissing`, the summary's `vinMissing`) — never stored.
- **Creating** (`POST /service-orders` with `vehicleConfigurationId`): what «find the car» made — a manual
  (typed) configuration only where the Betrieb has no vehicle-data connection (Anto, 2026-12-03;
  `vehicle.public.has_vehicle_data_connection`, `GET /service-orders/car-before-vin` → `typedCarAllowed`), else 422
  `service_order_configuration_not_identified`; one with a VIN or a record
  `…_configuration_has_vin`; no plate `…_plate_required`; `build` `configuration_mode_not_allowed`; one Sales,
  Stock or Valuation holds `…_configuration_held` (shared, an edit would change their car); another Betrieb's 404.
- **The plate first** (Anto, 2026-12-02: Aftersales works with the plate): the car's label is
  `«plate» · «brand model type»` (`configuration_car_label`), refreshed nightly from the configuration
  (`order_references`); the plate is the configuration's — the workshop's own data, read through
  `get_configuration_labels` in the row's Betrieb, **never the plate register** and so without ADR-085's audit.
  The phone shows it and finds the car by it (`technician_day`, `workshop_read`); the desk finds the car in the
  house by its exact plate (`GET /service-orders/car-in-house?plate=`, spaces and case ignored) so a second order
  joins its stay.
- **The stay** is keyed by the configuration (lock `aftersales.stay:{tenant}:configuration:{id}`, the partial
  unique index `uq_service_stay_running_configuration`); the arrival publishes `vehicleId: null` with
  `vehicleConfigurationId`, and Vehicle's odometer consumer skips it (no record; PR-3 carries the mileage). The one
  departure writer (`departure._lock_stay`, KAN-817) finds the stay the same way; Vehicle skips that mileage too.
- **Nothing done or billed before the VIN** (ADR-242 (5), T9): no clock start and no «done» on a position (409
  `service_order_vin_missing`, `clocks.refuse_vin_missing`; `work_follows` asserts it), and «Rechnungsbereit» stops
  first with `service_order_billing_vin_missing` (`billing._review`). «VIN fehlt» is a warning badge in D3's header, on
  the overview beside the car and in D1's column and filter «VIN fehlt» (`vinMissing`; its label is the filter's too). The planner's
  bookings carry the configuration's id as their opaque car (`planner_car_id`); PR-3 moves them to the record.
- **A configuration host like Stock** (KAN-270, KAN-633): `aftersales.service_order.configuration_attached`
  (`configurationId`) → `vehicle.configuration_taken_by_service_order`; `aftersales.public.referenced_configuration_ids`
  (orders and stays) in `CONFIGURATION_HOSTS`, never among the fenced hosts; reconciliation: both references
  and «names a configuration vehicle has not stamped as taken».
- **D2** (`ServiceOrderCreateDialog`): «Fahrzeug ohne VIN» opens the configurator in `record` only,
  `allowManual` = `typedCarAllowed`; a configuration with a VIN is refused in place (`HostCommitError`). **The plate is
  the host's** (the configurator has no plate field; only a plate lookup fills one): D2's required «Kontrollschild»,
  prefilled, PATCHed onto the configuration (If-Match) before the order is posted. The overlay entry's `onClose` gives
  the dialog back (kit close button, Escape). The search offers a car without its VIN in the house by its exact
  plate (`car-in-house`), and so does the plate field — an offer must be answered before the submit («Dieses
  Fahrzeug übernehmen» / «Nein, ein anderes»); taken, the order names that configuration and joins its stay.
- **The configurator keeps that car's identity** (KAN-916): whoever writes, `PATCH /configurations/{id}` on a configuration
  a workshop order or stay names refuses an empty plate (422 `configuration_plate_required`) and any VIN (409
  `configuration_vin_through_workshop`: the VIN arrives through the workshop, PR-3) — `HOSTS_KEEPING_CAR_IDENTITY` in
  `app/configuration_host_registry.py`, `record_writer_fence.car_identity_kept_by_host`.
- **The VIN arrives** (`services/vin_arrival.py::enter_vin`; criteria 3, 4): `POST /service-orders/{id}/vin` (If-Match),
  or `vin` on «Fahrzeug ist da» (entered first, the arrival then lands on the record). Vehicle's half first, on its own
  sessions and idempotent (`assign_vin_to_record_configuration`); then one transaction: every order and stay of the
  Betrieb naming the configuration and no record takes the record (the configuration id stays; history
  `service_order_vin_entered`), a running stay meeting the record's running stay joins it (KAN-860's rule, check 23; the
  row is merged, never re-keyed). Locks: configuration, record's merge lock, both stay locks, orders. Facts:
  `aftersales.service_order.vehicle_identified` → `planning.order_bookings_on_vehicle_identified` (the order's bookings
  move to the record, no version, the event name handed in by `app/worker.py`), `aftersales.service_stay.vehicle_identified`
  → `vehicle.odometer_on_vin_entered` (arrival and departure mileage, each with its day). 409 `service_order_vin_present`,
  `service_order_frozen`; reconciliation reports a row still before its VIN whose configuration has its record.
- Still to come (KAN-862): the screens of «VIN eintragen» (PR-3b), the road end to end (PR-4).
