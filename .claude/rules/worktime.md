---
paths:
  - "app/worktime/**"
  - "alembic/versions/worktime/**"
  - "tests/worktime/**"
---
<!-- Maintainer note. ADR-522 (Target Architecture) and «PRD - Time & Absence»
https://app.notion.com/p/4443e79334dd81d683e3e6a8597104c2 (binding; read the section before building against
a line). Written by KAN-1872 (2026-12-28). -->

# Worktime — working hours, breaks, presences and absences

- **A context of its own (ADR-522), directly above `platform`, below `planning`.** It calls `platform.public`
  only: users, locations, holidays, settings, notifications. `test_context_dependency_direction.py` holds both
  directions. Planning judges bookings from its own copy, fed by worktime's facts; no request of the planner calls
  into worktime (rule 11).
- **It owns** the working pattern of a person, the pattern templates and the fixed breaks (built: the tables);
  presences, absences, balances and the month's sheet come with their tickets.
- **No money:** no wage, rate or cost of a person in any table, payload or screen (ruling 255).
- **`worktime_person`**: one per user and Betrieb, made on the first write. Its `version` stands for all of the
  person's patterns: one If-Match and one row lock per person.
- **`worktime_pattern`**: valid from a day until the next one starts; the one in force is the latest with
  `valid_from` ≤ the day; earlier ones are kept. No day rows: the person does not work. No pattern in force: the
  hours are unknown. Two different answers, never merge them. `stamps` is dated with the pattern. The days are a copy
  of a template: `template_name` and `template_adapted` only, no template id, so a template may go.
- **Weeks:** `week` 1 or 2, `weekday` ISO 1 to 7; week 1 is the Monday week holding `valid_from`. The hours are local
  wall-clock times (Europe/Zurich), a second interval optional; a day off has no row (`models/day_hours.py`).
- **`worktime_template`**: a name once per Betrieb, folded by `app/core/text_fold.fold_name` into `name_key`
  (ADR-294; never a database `lower()`); at most one `is_full_time`, the full week a percent is measured against.
- **`worktime_break`**: `weekdays` is a bit mask (Monday 1 … Sunday 64); no location means every location; it is taken
  off the hours unless `counts_as_working_time`. Undated: a changed break changes past hours too, to be settled before
  balances are built.
- **The settings API** (`…/worktime/breaks`, `…/worktime/templates`; matrix row `worktime_settings`, the manager's alone):
  Verwaltung, so staff reach it and it opens before activation, and behind no module gate: working time is part of every
  Betrieb. A PUT replaces the whole record; one that says what is stored writes nothing. The session guard names these two
  modules, never the package: a router for a person's time is work and must not pass there.
- **«Vollzeit» moves:** giving it to a template takes it off the one that had it, with a new version and an audit row of
  its own, under the Betrieb's `lock_settings`. A full week has at least one working day.
- **Minutes (`services/weeks.py`, pure):** unpaid breaks are taken off as far as they lie within the hours, overlapping
  ones once; a two-week rhythm counts as the average, kept exact and rounded only for reading. A template, which has no
  location, is measured with the breaks that hold everywhere.
- **Every table carries `tenant_id`**, child tables too, and a child's foreign key is composite with it.
- **Labels:** `worktime.person_labels` and `worktime.break_locations` (`services/labels.py`, rules in
  `events-worker.md`); gauges `worktime.person` and `worktime.break_location`.
- **Ownership provider:** answers nothing; a leaver's patterns are about that person and stay.
- **Still planning's until the hours move:** `planning_working_hours` and its write path.
