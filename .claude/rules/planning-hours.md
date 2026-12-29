---
paths:
  - "app/planning/models/person_hours.py"
  - "app/planning/services/person_hours.py"
  - "app/planning/services/booking_rules.py"
  - "app/planning/consumers.py"
  - "app/planning/reconciliation.py"
  - "app/planning/api/resources.py"
  - "tests/cross_context/test_kan1872_*"
---
<!-- Maintainer note. ADR-522 (3), (4). Split from planning.md for its budget by KAN-1872 (2026-12-28). The owner's
side: worktime.md. -->

# Planning — its copy of the people's working hours

- **Working hours are worktime's (ADR-522 (3); KAN-1872).** Planning keeps a copy, `planning_person_hours`: one row
  per user and Betrieb, planner person or not, holding the `patterns` of `worktime.pattern.changed` as stated and the
  owner's version. Its only writer is the consumer `planning.person_hours_on_pattern_changed` (migration
  `7e3d5f08a1b9` filled it once): an older version changes nothing, the same one is written again (a restatement
  repairs). No request calls worktime (rule 11); the one read through `worktime.public`, `pattern_states`, is the
  reconciliation's.
- **Reading the copy (`services/person_hours.py`):** no pattern in force = unknown, quiet; in force without that day =
  off, warned. `ResourceRead.workingHours` is the week running today; `workingHoursValidFrom` null says unknown, so an
  empty list alone never does. A new pattern judges no booking already made.
- **Reconciliation of the copy:** one check reports a copy unlike the owner's state, a second the planner person with no
  copy at all (against the resource). An hour's grace each. Hours missing for somebody who is no planner person show
  only once they become one.
