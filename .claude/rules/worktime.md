---
paths:
  - "app/worktime/**"
  - "alembic/versions/worktime/**"
  - "tests/worktime/**"
  - "frontend/apps/dms/src/modules/worktime/**"
  - "frontend/apps/dms/src/modules/admin/components/workingTime/**"
  - "frontend/apps/dms/src/modules/admin/pages/WorkingTimePage*"
  - "frontend/apps/dms/src/modules/admin/pages/UserDetailPage*"
---
<!-- Maintainer note. ADR-522 (Target Architecture) and «PRD - Time & Absence»
https://app.notion.com/p/4443e79334dd81d683e3e6a8597104c2 (binding; read the section before building against
a line). Written by KAN-1872 (2026-12-28). -->

# Worktime — working hours, breaks, presences and absences

- **A context of its own (ADR-522), directly above `platform`, below `planning`.** It calls `platform.public`
  only: users, locations, holidays, settings, notifications. `test_context_dependency_direction.py` holds both
  directions. Planning judges bookings from its own copy, fed by worktime's facts; no request of the planner calls
  into worktime (rule 11).
- **It owns** the working pattern of a person, the pattern templates and the fixed breaks (built: tables, API, fact);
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
  Betrieb. A PUT replaces the whole record, so every field
  of the record is required and none is reset by being left out (inside a day, `week` defaults to 1 and the second
  interval to none); one that says what is stored writes nothing. The session guard names
  these modules and `api/patterns.py`, never the package: a router for presences or absences is work and must not pass
  there.
- **Its screen:** Verwaltung › Betrieb › «Arbeitszeit» (`WorkingTimePage`), one list at a time (`?list=templates`, `?list=categories`). The week
  form (`WeekFields`, `weekForm.ts`) is one for templates and patterns: it holds a time it cannot read as typed, and
  a refused day is named at the day. No sentence there promises stamping or absences before they are built.
- **«Absenzarten» (Z.09, `AbsenceCategoriesSection`):** the switches of one row are sent one after the other, each with
  the version of the answer before. A category in use is deactivated, never deleted. Its colour is a name; the shades
  are the kit's `category` tokens, which tell entries apart and mean nothing by themselves.
- **A person's screen (Z.10):** the user's own page, `?tab=worktime` (`PersonWorkingTime`). The pattern in force is text,
  never fields: a change is «Neues Modell ab …»; only one that has not started (`mayChange`) has a row menu. Its
  template is matched by name. Somebody of a sister Betrieb, no user of this one (404), has this tab alone.
- **«Zeit» (`/time`, `modules/worktime`; KAN-1873):** everybody's but Nexotec staff's (the API answers them 404), so it
  is no entry of Verwaltung. `?absence=<id>` opens one absence: notifications link there. What a reader may do is the
  server's `may`, how long an absence is and whom it goes to is its preview; the SPA repeats no rule of either.
- **`AbsenceLabel` alone draws a label** of an absence, in the planner too (from the module's `index.ts`): without a
  name it reads «Abwesend» and nothing hints that there is more. Its query keys start with `working-time` as
  Verwaltung's do, so a write on either screen refreshes both.
- **«Vollzeit» moves:** giving it to a template takes it off the one that had it, with a new version and an audit row of
  its own, under the Betrieb's `lock_settings`. A full week has at least one working day.
- **Minutes (`services/weeks.py`, pure):** unpaid breaks are taken off as far as they lie within the hours, overlapping
  ones once; a two-week rhythm counts as the average, kept exact and rounded only for reading. A template, which has no
  location, is measured with the breaks that hold everywhere.
- **A person's patterns (`…/worktime/people/{user_id}/patterns`; matrix row `working_patterns`, the manager's alone):** the
  person and their superior (`platform.public.get_line_manager_id`) read too, checked in the endpoint; anybody else 403.
  If-Match is the person's version, 0 before the first write; every answer is the person's whole state. Hours are entered
  only for who works in the Betrieb now; a leaver's stay readable.
- **Never backwards:** a pattern with `valid_from` before today (Zurich) is never changed or removed
  (`worktime_pattern_frozen`); a further one starts today or later, a person's only one on any day. So once one has
  started there is no way back to «hours unknown».
- **Targets (`services/targets.py`):** a person is measured with the breaks that hold everywhere and those of the primary
  location; the percent is that week by the «Vollzeit» template's week, both with this person's breaks; no such template,
  or nothing left of it: hours, no percent.
- **`worktime.pattern.changed` (`services/pattern_facts.py`):** the person's whole state with `version`, in the write's own
  transaction. `patterns: []`: hours unknown. A write that changes nothing states nothing.
- **Every table carries `tenant_id`**, child tables too, and a child's foreign key is composite with it.
- **Labels:** `worktime.person_labels` and `worktime.break_locations` (`services/labels.py`, rules in
  `events-worker.md`); gauges `worktime.person` and `worktime.break_location`.
- **Ownership provider:** answers nothing; a leaver's patterns are about that person and stay.
- **Moved from planning (migration `d4a6190be27c`):** each planner person's week became one pattern from the day the
  resource was created; before that day the hours are unknown. No fact was published: planning filled its copy itself.
- **`worktime.public`:** the fact's name and `pattern_states` (every person's state as the fact states it), for a
  consumer's nightly reconciliation only, never for a request.
