---
paths:
  - "app/aftersales/models/due_date.py"
  - "app/aftersales/services/due_date*.py"
  - "app/aftersales/services/due_kinds.py"
  - "app/aftersales/api/due_dates.py"
  - "app/aftersales/schemas/due_date.py"
  - "tests/aftersales/test_kan1529_*.py"
---

# Aftersales: the due date (build slice 11 «the due list»)

- **The due date** (slice 11 «the due list», KAN-1529, ADR-516; `services/due_dates.py`, `due_kinds.py`, the pure
  `due_date_rules.py`): `service_due_date` is one car at one Betrieb (car by the three-column pattern, **never a contact**),
  a kind, a date and/or a mileage, «was ansteht», `proposed`/`open`/`done`/`dismissed` (with a reason), versioned; «gebucht»,
  «ruht», «erinnert» are never stored (F-2). One open per car, Betrieb and kind (car lock + three partial unique indexes;
  declined work one per declined job). The fixed kinds are `DueKind`; the garage's own are `service_due_kind` (switched off,
  never deleted). Every rule takes «now» as a value. `/v1/due-dates`, `/v1/due-date-kinds`; gated by `service_orders` and
  `service_packages` until AS11-05. No fact yet. A vehicle merge moves them (`due_date_merge.py`); names nightly
  (`aftersales.due_date_labels`).
