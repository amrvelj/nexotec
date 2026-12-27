---
paths:
  - "app/vehicle/services/stock_purchase_record.py"
  - "app/vehicle/consumers.py"
  - "app/vehicle/models/vehicle_history.py"
  - "app/inventory/services/pipeline.py"
  - "app/inventory/services/purchase.py"
  - "scripts/*vehicle_record*.py"
  - "tests/cross_context/test_*vehicle_record*.py"
  - "tests/cross_context/test_kan1643_*.py"
---
<!-- Maintainer note. ADR-325, ADR-328. Split out of vehicle-mdm.md by KAN-1643 (2026-12-27, rule budget). -->

# A bought stock car's record learns the car (KAN-949)

- `vehicle.record_on_stock_purchase` (ADR-325) consumes `inventory.pipeline_vehicle.vin_assigned` (payload since
  KAN-949, additive: `configurationId`, `odometerKm`; `services/stock_purchase_record.py`): links the
  item's configuration to the record (taking the record's VIN when it carries none; one linked to
  another car or naming another VIN is left alone; audited `linked_on_stock_purchase`,
  `configuration.updated`), fills the record's catalogue variant (`matched`) and first registration
  **only where empty** (audited `update`, ADR-119's `summary_changed`), and records the mileage
  (the item's, else the configuration's) as source `stock_purchase` — a source a hand-entered reading
  may not claim (422). A fact from before KAN-949 names no configuration.
- **A stornoed car booked again** has its record, so no `vin_assigned`: `vehicle.odometer_on_stock_purchase` (KAN-1643)
  reads `odometerKm` from `inventory.stock_item.purchased` when `promoted` is false; the km this Betrieb's last purchase
  gave the record adds nothing.
- Cars bought before (KAN-1089, ADR-328): `scripts/backfill_vehicle_record_from_stock_purchase.py`
  through the consumer's own write; one reading at most, judged as of its date; `--commit` refuses
  while a `vin_assigned` fact is unapplied.
