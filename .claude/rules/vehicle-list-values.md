---
paths:
  - "app/vehicle/services/list_values.py"
  - "app/vehicle/services/vehicle_grid.py"
  - "app/vehicle/services/search.py"
  - "app/vehicle/services/plate.py"
  - "app/vehicle/services/vehicle_history.py"
  - "app/vehicle/services/service_stay_readings.py"
  - "app/vehicle/models/group_vehicle.py"
  - "app/vehicle/models/vehicle_mdm.py"
  - "app/group_vehicle_fill.py"
  - "scripts/list_query_measure.py"
  - "scripts/measure_vehicle_list_query_performance.py"
  - "tests/**/test_kan1112_*.py"
---
<!-- Maintainer note. KAN-1112, ADR-NEW-1112 (amends ADR-340, ADR-039, ADR-043, ADR-179). -->

# What the list «Fahrzeuge» sorts and filters by (KAN-1112, ADR-NEW-1112)

- **One row per dealer group and car** (`vehicle_group_vehicle`) carries every value of the list: copies of the
  record's fields, the catalogue's names, the current mileage, the plate current in that group's register, the
  equipment lists as text. `services/list_values.py` is the one definition; nothing else works one out.
- **Whoever writes a car, a mileage or a plate ends with `list_values.refresh_list_rows(db, [vehicle_id])`** in the
  same transaction, before the commit (`test_vehicle_writers_refresh_the_list_rows.py`). It locks the car's
  `vehicle_mdm` row, then works out: a writer of a plate or a reading's car calls `lock_cars` first (order: the plate's
  lock, the cars in id order, their plates and readings, their list rows). Never open a second session that writes the
  car while the first holds it: Postgres does not see that wait.
- **A new list column** is a column here, in `LIST_VALUES`, `list_values()` and the registry (`vehicle_grid.py`), with a
  migration that fills it. A copied field keeps the record's attribute name (the page's cursor reads it from the record).
- **A row holds until `refresh_due_on`**, the day a plate of the car next starts or ends in the group; a row nobody
  worked out is due since 1900. `group_vehicle.known_rows` works due cars, and those of a pending fact, out live and
  joins them by UNION ALL: its conditions stay **outside** the union, or Postgres sorts the whole group.
- **Counted and searched on the group's rows alone** (`run_list_query(keys=…)`), never through the join to
  `vehicle_mdm`: a condition reads only the list row. Up to `FEW_MATCHES` cars are found in one read and then taken by
  id. While no row is due the count asks no `refresh_due_on` (`KnownRows.counted`), so the sort's index alone answers it;
  the page always asks. A set read from the catalogue stays inside a function (`coalesce(… IN (…), false)`), or Postgres joins it car by car.
- The daily fill writes due rows again; the nightly check reports a value a writer missed and repairs nothing. A
  renamed brand filters by its new name at once and takes its place in the order with the fill.
- **An index per sort only where the measurement asks for one** (ADR-179), a pair per column: (group, value, car),
  ascending and descending, both with NULLS LAST; one index read backwards does not serve the other direction. One
  more carries what the search text is looked for in: a new part of the search goes into its INCLUDE.
  `scripts/measure_vehicle_list_query_performance.py` (`--keep`, then `--reuse <name>`) decides, at 200'000 cars.
- The car's own page still works the mileage out on every read (FR-V-07); only the list keeps a copy.
