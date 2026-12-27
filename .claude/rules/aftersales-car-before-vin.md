---
paths:
  - "app/aftersales/services/car_before_vin.py"
  - "app/aftersales/services/configuration_reference.py"
  - "alembic/versions/aftersales/ecc782a5d064_kan862_car_before_its_vin.py"
  - "tests/aftersales/test_kan862_*.py"
  - "tests/cross_context/test_kan862_*.py"
  - "app/aftersales/services/vin_arrival.py"
  - "app/aftersales/services/car_names.py"
  - "tests/aftersales/test_kan942_*.py"
  - "frontend/apps/dms/src/modules/aftersales/components/order-detail/*Plate*"
  - "frontend/apps/dms/src/modules/aftersales/components/order-detail/Vin*.tsx"
  - "frontend/apps/dms/src/modules/aftersales/components/order-detail/useVinOtherOrders.ts"
  - "frontend/apps/dms/src/modules/aftersales/components/ServiceOrderCreateDialog*"
  - "frontend/apps/dms/src/modules/aftersales/components/useKnownCars.ts"
  - "frontend/apps/dms/src/modules/aftersales/components/order-detail/ArrivalDialog*"
---
<!-- Maintainer note. KAN-862 (Anto, 2026-12-02, «record only»); ADR-242 as amended (ADR-441), ADR-085 (superseded by ADR-361, KAN-1129); ruling 185 of
«Build slice 1 - the order backbone». Written by KAN-862, given its note by KAN-1044 (drift audit 2026-12-07).
Last verified against main@e3ef324 (2026-12-21). -->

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
  Stock or Valuation holds `…_configuration_held` (shared, an edit would change their car); another Betrieb's 404. A plate on another car: below.
- **The plate first** (Anto, 2026-12-02: Aftersales works with the plate): before the VIN the car's label is
  `«plate» · «brand model type»` (`configuration_car_label`), the plate the configuration's (`get_configuration_labels`),
  never the register's. **With its record** (Anto, 2026-12-24; ADR-441): «Kontrollschild · Marke Modell», the plate
  from the group's register; without one, make, model and VIN — one writer, `services/car_names.py`. The VIN is a copy
  beside it (`service_order.vehicle_vin`: D1's search and hidden column, D3, P2). Names follow a plate by its fact
  (`aftersales.car_names_on_plate_*`), then nightly (`order_references`).
  The phone shows it and finds the car by it (`technician_day`, `workshop_read`); the desk finds the car in the
  house by its exact plate (`GET /service-orders/car-in-house?plate=`, spaces and case ignored) so a second order
  joins its stay.
- **The stay** is keyed by the configuration (lock `aftersales.stay:{tenant}:configuration:{id}`, the partial
  unique index `uq_service_stay_running_configuration`); the arrival publishes `vehicleId: null` with
  `vehicleConfigurationId`, and Vehicle's odometer consumer skips it (no record; the mileage follows on the VIN, `vehicle.odometer_on_vin_entered`, below). The one
  departure writer (`departure._lock_stay`, KAN-817) finds the stay the same way; Vehicle skips that mileage too.
- **Nothing done or billed before the VIN** (ADR-242 (5), T9): no clock start and no «done» on a position (409
  `service_order_vin_missing`, `clocks.refuse_vin_missing`; `work_follows` asserts it), and «Rechnungsbereit» stops
  first with `service_order_billing_vin_missing` (`billing._review`). «VIN fehlt» is a warning badge in D3's header, on
  the overview beside the car and in D1's column and filter «VIN fehlt» (`vinMissing`; its label is the filter's too). The planner's
  bookings carry the configuration's id as their opaque car (`planner_car_id`); the VIN's entry moves them to the record (`planning.order_bookings_on_vehicle_identified`, below).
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
  `configuration_vin_through_workshop`; once the car has its VIN `configuration_vin_corrected_in_workshop`, which names
  «VIN korrigieren») — `HOSTS_KEEPING_CAR_IDENTITY` in
  `app/configuration_host_registry.py`, `record_writer_fence.car_identity_kept_by_host`.
- **The VIN arrives** (`services/vin_arrival.py::enter_vin`; criteria 3, 4): `POST /service-orders/{id}/vin` (If-Match),
  or `vin` on «Fahrzeug ist da» (`enter_vin_on_arrival`: what the desk typed, a car already here and — through Vehicle's
  read `find_record_for_configuration_vin` — a record the VIN names that is here already (409 `service_order_vin_car_here`:
  «VIN eintragen» joins its stay; Anto, 2026-12-03; ADR-242 T20) are refused before the VIN is written, after the frozen order and If-Match as «VIN eintragen» refuses them; a VIN its record
  already has is a retry; only a race still joins a stay there, with no second arrival). A pre-1981 chassis number is taken (`vehicle-configurator-record-writers.md`). Vehicle's half first, on its own
  sessions and idempotent (`assign_vin_to_record_configuration`); then one transaction: the order and **the other orders of
  the car the desk confirmed** (`alsoOrderIds`; absent = all; Anto, 2026-12-03) take the record (history
  `service_order_vin_entered`), with the stays holding them; a running stay meeting the record's running stay joins it
  (KAN-860's rule, check 23; merged, never re-keyed); then every open order of the record is held by its running stay
  (decision 61; `service_order_joined_stay`). **An unticked order is another car** (ADR-242 T16): it keeps the
  configuration without the VIN and leaves a stay of this car (`service_order_left_stay`); the car the VIN names takes a
  copy (`copy_configuration_for_host`, own session, discarded if the workshop's half fails; `configuration_attached` for
  it); a stay holding only unticked orders stays. Locks: first the entry's own `aftersales.vin_entry:<configuration>`,
  held from before the car is read to the commit, Vehicle's half included (KAN-938: one entry per car at a time, so
  another desk's VIN never lands between the under-lock check and the commit); then the configurations', the record's
  merge lock (a merged record followed to the one alive), the stay locks, every order of the car in id order. Facts:
  `aftersales.service_order.vehicle_identified` (with `fromCarId`, the car the order left, KAN-939) →
  `planning.order_bookings_on_vehicle_identified` (every booking of the order carrying that car moves to the record under the booking lock; no version; the event name handed in by
  `app/worker.py`), `aftersales.service_stay.vehicle_identified` → `vehicle.odometer_on_vin_entered` (arrival and departure
  mileage, each with its day). 409 `service_order_vin_present`, `…_vin_orders_changed`, `…_vin_entry_unfinished` (an
  earlier entry wrote the VIN and did not finish: no order can be told apart then), `…_car_changed`, `service_order_frozen`;
  reconciliation reports a row still before its VIN whose configuration has had its record for the outbox grace.
- **Its plate enters the register with the VIN** (ADR-441; `vehicle/services/workshop_plate.py`), in Vehicle's half,
  source `workshop_before_vin` (typed, unverified; nothing else takes it); it stays there when the workshop's half is
  refused. On another car of the group: 409 `plate_current_on_other_vehicle` before anything is written; the desk answers (`PlateQuestion`): «Ja, dieses Fahrzeug» = that car's VIN, «Nein, neues Fahrzeug» =
  `plateMoveFrom`, «Wechselschild» = `plateWechselschildWith`. No Swiss plate: not recorded, the VIN goes in.
  The VIN of a car whose own assignment began and ends today («Nein» answered for the same car) records it again from tomorrow (KAN-1664).
- **The same question in D2, before the order is saved** (ADR-441; `useKnownCars`, `GET /service-orders/known-cars?plate=`):
  at the car the search found by its plate and under «Kontrollschild». `POST /service-orders` with `plateMoveFrom` /
  `plateWechselschildWith`; a car before its VIN whose plate is on another car is 409 without an answer. The order states it
  (`aftersales.service_order.plate_answered`, `plateAnswer`: assignments, never the plate) and `vehicle.plate_on_order_answered`
  writes the register: a car with its record takes the plate (source `register`; alone, if the other's ended meanwhile), one before its VIN ends the other's, and a
  Wechselschild waits on the configuration (`plate_shared_with_id`) for the VIN, which then asks nothing.
- **The screens** (PR-3b): D3 «Übersicht» offers «VIN eintragen» beside «VIN fehlt» (`VinEntryDialog`), and D14 «Fahrzeug
  ist da» an optional VIN field (`ArrivalDialog`); both list the car's other orders before its VIN, each ticked
  (`GET /service-orders/{id}/vin/other-orders` = `vin_arrival.other_orders_before_vin`, the very list `alsoOrderIds` is
  judged against; `useVinOtherOrders`, `VinOtherOrdersChecklist`; ticked afresh on every opening and on a re-read after
  that 409 or a failed read, never refetched on focus or reconnect; an unticked order stays unticked while listed), and always send the ticked ids and the list shown (`shownOrderIds`): any other list of the car's orders now is
  409 `…_vin_orders_changed`, so no order is told apart or taken along unseen (ADR-242 T22). That 409 reads the list again.
- **«VIN korrigieren»** (KAN-935, ruling 234): `aftersales-vin-correction.md`.
- **The road end to end** (criterion 6, PR-4): `tests/cross_context/test_kan862_the_road.py` — typed car by plate and
  model, order, booking, «Fahrzeug ist da», «Fertig», clock and «Rechnungsbereit» refused, «VIN eintragen», the plate in the
  register with the search and the name by it, the clock started — every fact delivered by the worker's own registry (`register_handlers` + `poll_once`), none retried or dead.
