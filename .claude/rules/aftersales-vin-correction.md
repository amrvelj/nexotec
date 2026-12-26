---
paths:
  - "app/aftersales/services/vin_correction*.py"
  - "app/vehicle/services/configuration_vin_correction.py"
  - "app/vehicle/services/corrected_plate.py"
  - "app/vehicle/services/service_stay_readings.py"
  - "tests/aftersales/test_kan935_*.py"
  - "tests/vehicle/test_kan935_*.py"
  - "tests/*/test_kan1630_*.py"
  - "frontend/apps/dms/src/modules/aftersales/components/order-detail/VinCorrection*.tsx"
  - "frontend/apps/dms/src/modules/aftersales/components/order-detail/useVinCorrectionOrders.ts"
---
<!-- Maintainer note. KAN-935 (ruling 234), ADR-447. Split from `aftersales-car-before-vin.md` when KAN-942
(ADR-441) met it there (the 12,000-byte budget). Last verified against main@f1faf696 (2026-12-26). -->

# Aftersales: «VIN korrigieren» (KAN-935, ADR-447)

- **«VIN korrigieren»** (KAN-935, ruling 234; `services/vin_correction.py`, `GET`/`POST …/{id}/vin-correction`, If-Match,
  `VinCorrectionDialog`): the role aftersales and the manager, with a reason (audited), on an order whose VIN was entered on
  it (it names the configuration too, else 409 `…_vin_not_entered_here`), while the car is in the house. Vehicle's half
  first (`correct_record_configuration_vin`, once per configuration that moves), all taken back if a part fails; the
  entry's locks for each, then both records' merge locks. Every order naming the configuration follows, a further one
  naming the wrong record when ticked; unticked it is the other car's and leaves the running stay. **An order with its own
  configuration has that corrected with it**, and all orders naming it follow together or not at all (409
  `…_vin_correction_orders_together`); a refusal on it names them (`carOfOrderNumbers`).
- **Whose arrival it is: one rule** (`vin_correction_car.py`, `own_arrivals`): a car has the arrivals received for no order but
  its own: the orders of the configuration the stay names (received before the VIN), else the one received on
  (`receivedOnOrderId` in the history), never one told apart from it since. So go all its stays with both mileages; the other
  car's orders leave the running one for that car's own arrival, if it ended there, unless the car left since. Without the
  key (older history) a past visit goes only with all orders.
- **Listed**: the orders of the running stay, and of this car's past visits those opened since the entry or with a typed car;
  **proposed**: those opened since on a stay of this car or typed with its plate in the running one; none with another plate
  or told apart, unless moved along before.
  «Rechnungsbereit» stops the correction, by order number, on an order that follows, one of the running stay, and one opened
  since for this car that left with it. The facts name the cars left: `formerCarIds` (Planning's bookings),
  `correctedFromVehicleId` (Vehicle's readings, one per stay and moment: `services/service_stay_readings.py`).
- **The corrected car's name**: each order and stay that moves is named afresh from the right record, an order with its VIN
  beside the name (`services/car_names.py`, ADR-441). **The plate goes along** (KAN-1630, `app/vehicle/services/corrected_plate.py`):
  the assignment «VIN eintragen» wrote into the group's register moves to the right record with its days, inside Vehicle's
  half and taken back with it; one recorded by hand, or not at the entry, stays. Nothing is asked for it. A right car that
  carries the plate itself keeps its own; corrected on from there, the first assignment goes along with its former days.
