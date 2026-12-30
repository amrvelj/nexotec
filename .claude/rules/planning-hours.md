---
paths:
  - "app/planning/models/person_hours.py"
  - "app/planning/services/person_hours.py"
  - "app/planning/*/fixed_break*.py"
  - "app/planning/*/person_absence*.py"
  - "app/planning/services/person_days.py"
  - "app/planning/services/absence_labels.py"
  - "app/planning/*/candidates.py"
  - "app/planning/services/booking_rules.py"
  - "app/planning/services/booking_marks.py"
  - "app/planning/services/planner_day.py"
  - "app/planning/consumers.py"
  - "app/planning/reconciliation.py"
  - "app/planning/api/resources.py"
  - "tests/cross_context/test_kan1872_*"
  - "tests/cross_context/test_kan1874_*"
  - "tests/planning/test_kan1874_*"
---
<!-- Maintainer note. ADR-522 (3), (4). Split from planning.md for its budget by KAN-1872 (2026-12-28). The owner's
side: worktime.md. Breaks and absences by KAN-1874 (2026-12-30). -->

# Planning — its copies of the people's working hours, breaks and absences

- **Working hours are worktime's (ADR-522 (3); KAN-1872).** Planning keeps a copy, `planning_person_hours`: one row
  per user and Betrieb, planner person or not, holding the `patterns` of `worktime.pattern.changed` as stated and the
  owner's version. Its only writer is the consumer `planning.person_hours_on_pattern_changed` (migration
  `7e3d5f08a1b9` filled it once): an older version changes nothing, the same one is written again (a restatement
  repairs). No request calls worktime (rule 11): only `reconciliation.py` reads through `worktime.public`
  (`pattern_states`, `availability_of`; `test_planning_asks_worktime_only_at_night.py`).
- **Reading the copy (`services/person_hours.py`):** no pattern in force = unknown, quiet; in force without that day =
  off, warned. `ResourceRead.workingHours` is the week running today; `workingHoursValidFrom` null says unknown, so an
  empty list alone never does; `workingHoursNextFrom` names the next pattern's first day. A new pattern judges no
  booking already made.
- **The hours of a date (`intervals_on`)** are the one source of the warning and of the page's hatching: the planner day
  answers `people`, one entry per person resource of the location, `hoursKnown` and the `intervals` as instants. The page
  never works out a weekday or a week of a two-week rhythm.
- **Reconciliation of the copy:** one check reports a copy unlike the owner's state, a second the planner person with no
  copy at all (against the resource). Both wait until the owner's last write of the person is an hour old; a copy whose
  person worktime does not know is reported at once. Hours missing for somebody who is no planner person show
  only once they become one.
- **The copies of breaks and absences (KAN-1874; `planning_break`, `planning_absence`):** one row per record of the
  owner, by its version like the hours. `planning.breaks_on_break_changed` and
  `planning.absences_on_absence_{requested,approved,changed,cancelled}` are their only writers. A removed break
  (`removed`) and a refused or withdrawn absence stay as rows, or an older fact arriving late would bring them back:
  every reader filters. `category_label` only for who may see the category; `everyone_label` null reads «Abwesend».
  An absence is applied under the booking lock.
- **First fill and repair:** `scripts/restate_worktime_facts.py` (dry run by default) has worktime state patterns,
  breaks and absences again at the version they have; no migration reads worktime's tables for the last two.
- **`person_absent` (ADR-522 (5))** is a warning code and a cause of «Neu einplanen», the person's resource named, never
  why he is away. Only an approved absence warns and marks; a requested one is listed and takes nothing. It stands beside
  `outside_working_hours`; half days follow the person's hours of the day. An approved absence arriving marks
  (`booking_marks.mark_bookings_of_absence`) the bookings to come it newly takes time of against its own earlier state;
  not one booked knowing of it: the overruled warning keeps the ids of the absences approved then
  (`planning_overruled_warning.absence_ids`), so any other absence is news, the known one withdrawn or not. It moves nothing,
  a withdrawal clears no mark, and a block stays a block. Who starts work although absent loses the mark and keeps the
  warning overruled by the clock start; a shared booking he leaves then names the next colleague who is absent.
- **`services/person_days.py`** is the one place that works out a person's day: hours, breaks, absences and the plannable
  minutes = pattern less unpaid breaks less approved absences, each minute once; None when the hours are unknown. Public
  holidays, free days and opening times are not taken off (KAN-1769).
- **The planner day's `people`** carry breaks (none on a day off), absences and `plannableMinutes`. **Why somebody is away**
  is `services/absence_labels.py`'s alone to tell: the category, and a requested absence at all, only to who may write
  the matrix row `planner`, of an active person, and never to a Nexotec account or a support session. Reading the planner
  is not enough, since the Betrieb may open it to other roles; those get `everyone_label` or nulls («Abwesend»).
- **`GET …/planning/candidates` (`services/candidates.py`):** the active people a booking at that time would raise no
  warning about: not away, not blocked, not outside known hours. Another booking rules nobody out. Who has only asked
  for an absence stays in, with `requestedAbsence` as the hint (null for who may not know).
- **The nightly comparison (`reconciliation.py`):** `person_days` against `worktime.public.availability_of` for every planner
  person, 31 days back to 366 ahead, labels included. It finds a copied break or absence changed by hand or lost and
  reports the person's resource. A Betrieb with a pending fact of worktime waits a night; a dead one does not. Whatever
  `person_days` learns to take off, `availability_of` must learn too, or every person is reported.
