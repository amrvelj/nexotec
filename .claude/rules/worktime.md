---
paths:
  - "app/worktime/**"
  - "alembic/versions/worktime/**"
  - "tests/worktime/**"
  - "frontend/apps/dms/src/modules/worktime/**"
  - "frontend/apps/dms/src/modules/admin/components/workingTime/**"
  - "frontend/apps/dms/src/modules/admin/pages/WorkingTimePage*"
  - "frontend/apps/dms/src/modules/admin/pages/UserDetailPage*"
  - "app/planned_people_registry.py"
  - "app/core/person_day.py"
  - "scripts/restate_worktime_facts.py"
  - "app/platform/organisation/services/closure_days.py"
  - "app/platform/organisation/services/non_working_days.py"
  - "frontend/apps/dms/src/modules/admin/components/locations/*losure*"
  - "frontend/apps/dms/src/modules/admin/components/locations/CompanyHolidaysDialog.tsx"
---
<!-- Maintainer note. ADR-522 (Target Architecture) and «PRD - Time & Absence»
https://app.notion.com/p/4443e79334dd81d683e3e6a8597104c2 (binding; read the section before building against
a line). Written by KAN-1872 (2026-12-28), absences by KAN-1873 (2026-12-29), closures by KAN-1882
(2026-12-30). -->

# Worktime — working hours, breaks, presences and absences

- **A context of its own (ADR-522), directly above `platform`, below `planning`.** It calls `platform.public`
  only: users, locations, holidays, settings, notifications. `test_context_dependency_direction.py` holds both
  directions. Planning judges bookings from its own copy, fed by worktime's facts; no request of the planner calls
  into worktime (rule 11).
- **It owns** a person's working pattern, the pattern templates, the fixed breaks, the absences and their categories
  (tables, API, facts) and the presences (`worktime-presence.md`); balances and the month's sheet: later.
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
  off the hours unless `counts_as_working_time`. It is the break as it stands now; what held on a past day is its states'
  (`worktime-presence.md`). Every write states the whole break (`worktime.break.changed`, `services/break_facts.py`); a removal
  says `removed`, one version higher.
- **The settings API** (`…/worktime/breaks`, `…/worktime/templates`; matrix row `worktime_settings`, the manager's alone):
  Verwaltung, so staff reach it and it opens before activation, and behind no module gate: working time is part of every
  Betrieb. A PUT replaces the whole record, so every field
  of the record is required and none is reset by being left out (inside a day, `week` defaults to 1 and the second
  interval to none); one that says what is stored writes nothing. The session guard names
  `api/breaks.py`, `templates.py`, `patterns.py` and `categories.py`, never the package: `absences.py` and `away.py` are
  work and do not pass there, nor will presences.
- **Its screen:** Verwaltung › Betrieb › «Arbeitszeit» (`WorkingTimePage`), one list at a time (`?list=templates`, `?list=categories`). The week
  form (`WeekFields`, `weekForm.ts`) is one for templates and patterns: it holds a time it cannot read as typed, and
  a refused day is named at the day. No sentence there promises stamping before it is built.
- **«Absenzarten» (Z.09, `AbsenceCategoriesSection`):** the switches of one row are sent one after the other, each with
  the version of the answer before. A category in use is deactivated, never deleted. Its colour is a name; the shades
  are the kit's `category` tokens, which tell entries apart and mean nothing by themselves.
- **A person's screen (Z.10):** the user's own page, `?tab=worktime` (`PersonWorkingTime`). The pattern in force is text,
  never fields: a change is «Neues Modell ab …»; only one that has not started (`mayChange`) has a row menu. Its
  template is matched by name. Somebody of a sister Betrieb, no user of this one (404), has this tab alone.
- **«Zeit» (`/time`, `modules/worktime`; KAN-1873):** everybody's but Nexotec staff's (the API answers them 404), so it
  is no entry of Verwaltung. `?absence=<id>` opens one absence: notifications link there. What a reader may do is the
  server's `may`, how long an absence is and whom it goes to is its preview; the SPA repeats no rule of either.
- **On the phone it is `/my-time` (`PhoneTimePage`, Z.13)**, under `PhoneLayout` and behind no module; `/time` in a phone's
  window redirects there with its query. «Krank melden» is today, whole or from now to the end of the pattern's day, and
  asks nothing about the illness. Its kind is the choice with `isSickness` (`seed_code`, whatever its name now);
  none offered: the person chooses. The workshop's phone menu leads there by address, never by import.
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
- **Categories (`worktime_absence_category`; `…/absence-categories`, the manager's):** ten samples copied once per Betrieb on
  the first read (`services/starting_set.py`), named in its language; while still samples they follow a change of it.
  A changed name, colour or visibility states the absences to come again. `…/absence-choices` is everybody's.
- **`worktime_absence`** is one period (`app/core/person_day.py`: whole, half, hours, or a weekly series with days taken
  out), never rows per day. How many days it takes is counted on every read (`services/counting.py`), never stored: a public
  holiday and a free day do not count, Betriebsferien do; no pattern: unknown, not 0. Two live ones never overlap,
  except a single one over a series.
- **Closed days are platform's (`location_closure`; KAN-1882):** an extra free day (paid; half or yearly only as one single
  day) or Betriebsferien (whole days, never yearly). `closure_days.closures_on` alone says which days they are; worktime
  asks `platform.public.location_non_working_days`.
- **A day's target (`target_minutes_on`):** a whole holiday or free day 0, a half one exactly half the day's; Betriebsferien
  leave it as it is, only the person's «Ferien» lower it: who works through keeps it.
- **«Ferien» from Betriebsferien (`services/closure_holidays.py`, `…/closures/{id}/holidays`):** a manager's own second step after the
  closure, never one transaction with it (ADR-047) and never by itself: the screen proposes, the manager sends. One approved
  absence per person with `source_closure_id`; repeating it doubles nobody, moved dates are followed for who is named, a
  withdrawal works after the closure is gone. Somebody away already, or with a change asked, is left alone. The screen
  (the location's page) withdraws before it deletes, and offers neither step to staff or before activation.
- **States:** requested → approved, refused or withdrawn; approved → withdrawn. Who may move them stands in one place, the
  head of `services/absences.py`: nobody decides on their own request, and what a person may not do with an approved
  one they ask for (`worktime_absence_change`, one at a time).
- **Two matrix rows for a write:** one's own absence asks `own_time`, somebody else's `team_time`. A route that learns
  whose it is only from the record checks the row after opening it (`_refuse_unless_writes_for`).
- **Who sees the category (Z-D-11):** `services/absence_views.py` alone decides; no route builds a label itself. The person,
  the superior, a manager and who plans the person; the rest get no name, colour or id. A Nexotec account and a
  support session never. `tests/cross_context/test_kan1873_category_is_withheld.py` walks every route and schema.
  Neither note nor refusal reason is in a fact, the audit log or a notification; no diagnosis field, no upload.
- **Who plans a person** is planning's to say, which sits above: `register_planned_people` (`worktime.public`), filled by
  `app/planned_people_registry.py` from `app/main.py` and the worker. Unregistered, nobody is planned and the planner reads
  «Abwesend». Any other question worktime has upwards takes such a door, never an import.
- **Facts `worktime.absence.requested`, `.approved`, `.changed`, `.cancelled` (`services/absence_facts.py`):** the whole absence
  after the write, with `categoryLabel` and `everyoneLabel` (null: «Abwesend»). Platform tells the people from them.
  `services/restating.py` states everything again for a copy (occasion `restated`: nobody is told).
- **Labels:** `worktime.person_labels` (a person's and an absence's user name) and `worktime.break_locations` (`services/labels.py`, rules in
  `events-worker.md`); gauges `worktime.person` and `worktime.break_location`.
- **Ownership provider:** answers nothing; a leaver's patterns are about that person and stay.
- **`worktime.public`:** the facts' names; `pattern_states` and `availability_of` (hours, breaks, absences, plannable
  minutes per person and day) for a nightly reconciliation only, never a request.
