---
paths:
  - "app/worktime/models/presence.py"
  - "app/worktime/models/break_history.py"
  - "app/worktime/models/fixed_break.py"
  - "app/worktime/services/break*.py"
  - "app/worktime/services/counting.py"
  - "app/worktime/services/clock.py"
  - "app/worktime/services/intervals.py"
  - "app/worktime/services/stamps.py"
  - "app/worktime/services/corrections.py"
  - "app/worktime/services/presence_rights.py"
  - "app/worktime/services/day_facts.py"
  - "app/worktime/services/day_math.py"
  - "app/worktime/services/days.py"
  - "app/worktime/schemas/presences.py"
  - "app/worktime/api/stamps.py"
  - "app/worktime/api/days.py"
  - "app/worktime/reconciliation.py"
  - "tests/worktime_presence_support.py"
  - "alembic/versions/worktime/*presence*"
  - "alembic/versions/worktime/*breaks_by_date*"
  - "tests/worktime/test_kan1876*"
  - "tests/worktime/test_kan1878*"
  - "frontend/apps/dms/src/modules/worktime/myStamp.ts"
  - "frontend/apps/dms/src/modules/worktime/useBreakMark.ts"
  - "frontend/apps/dms/src/modules/worktime/components/Stamp*"
  - "frontend/apps/dms/src/modules/worktime/components/AfterStamp*"
  - "frontend/apps/dms/src/modules/worktime/day*.ts"
  - "frontend/apps/dms/src/modules/worktime/presenceForm.ts"
  - "frontend/apps/dms/src/modules/worktime/components/*Day*"
  - "frontend/apps/dms/src/modules/worktime/components/*Today*"
  - "frontend/apps/dms/src/modules/worktime/components/WeekTable*"
  - "frontend/apps/dms/src/modules/worktime/components/*EndDialog*"
  - "frontend/apps/dms/src/modules/worktime/components/*Correction*"
  - "frontend/apps/dms/src/modules/worktime/components/*Presence*"
  - "frontend/apps/dms/src/modules/worktime/pages/*Time*"
  - "frontend/apps/dms/e2e-layout/timeWeek.layout.ts"
  - "frontend/apps/dms/e2e-layout/phoneStamp.layout.ts"
---
<!-- Maintainer note. «PRD - Time & Absence» https://app.notion.com/p/4443e79334dd81d683e3e6a8597104c2 (binding),
ADR-522. Written by KAN-1876 (2026-12-30); loads beside worktime.md. -->

# Presences — «Kommen» and «Gehen»

- **`worktime_presence` is one row from «Kommen» to «Gehen»**, on the person (`worktime_person`), of the local day it
  started on, whatever hour it ends. At most one is open per person and day, by a partial unique index. Two Betriebe of
  one user know nothing of each other's.
- **«Gehen fehlt» is no state:** it is an open presence of an earlier day. Nothing runs at midnight, and no tap ends it;
  its end is asked for.
- **Every write of a person's time holds `locks.lock_person` first** and reads the clock after it (`clock.now`, the one
  clock, which tests set). A second tap finds what the first wrote and writes nothing. No version of the person moves.
- **Whole minutes, cut and never rounded**, both ends alike; the exact instants stay in `…_recorded_at`. Durations are
  between instants (`intervals.py`), never wall-clock times.
- **Stamping is refused only to somebody without a pattern in force that says `stamps`**; no hour, day off, holiday or absence
  refuses it. An open presence can always be ended.
- **Append-only in the database:** a presence is never removed and only its times move; its person, day and first origin
  stay, and where and when its end was recorded is written once (a second trigger of worktime's own).
  Every time entered by hand, a missing end completed among them, writes a `worktime_presence_correction` with old and
  new times in the same transaction: the night reports times that neither a stamp nor a correction accounts for.
- **A stamp writes no audit row** (the presence is the record, as with the order's clock). **No location of the phone** is taken or kept,
  and `source` is what the client says: shown, deciding nothing.
- **Who writes times by hand:** the table at the head of `services/presence_rights.py`, once for the refusal and for the
  `may` a screen reads. The person: today, and the end of a missing «Gehen» of any day; the superior and a manager: any
  day, with a reason of five characters or more. The reason is in the correction and its read, never in the audit log.
- **`worktime.day.corrected` (`services/day_facts.py`):** stated when somebody else than the person wrote the time (`kind`
  `added`, `times` or `break`), never for their own. Platform tells the person; neither the fact nor the notification holds the
  times or the reason: those are read in the day. Its link is `/time?day=YYYY-MM-DD`, which
  opens that day on the desk's page and the phone's (`test_backend_links_open_a_screen.py`).
- **A hand-written time** is not ahead, stays on the presence's day, ends within 24 hours, meets no other presence of
  the person, sought by instants and never by day. An end moves and never goes away; nothing is deleted: the same start and
  end counts nothing. A presence is added only to a day whose pattern stamps.
- **What a day comes to is worked out in `services/day_math.py` alone** (pure; its head has the rules), loaded by
  `services/days.py` with a fixed number of queries. No other service, route or screen adds minutes up. Unknown is null,
  never 0; a total ends with yesterday.
- **An unpaid break lowers the target, and comes off stamped time as far as the person was present during it**, in
  `day_math._stamped` alone. One marked «nicht gemacht» takes nothing off and still lowers the target.
- **A past day keeps its breaks (KAN-1878):** every write of a break appends the whole of it to `worktime_break_state`,
  holding from the day it is saved; a removed break keeps its row (`removed_at`). What a day came to, and the days an
  absence takes, ask `break_calendar.py`; what looks ahead (templates, patterns, `availability_of`) asks `list_breaks`. The
  location is the person's primary one now: platform keeps no history of it. The night compares each break with its last state.
- **«Pause nicht gemacht» (`break_marks.py`, `worktime_break_mark`):** only a break the person was present for; who may is
  who may change the times of that day, without a reason. Each word is a row that stays, the last holds. By somebody else
  it is a `worktime.day.corrected` of kind `break`, which does not name the break.
- **The Labour Act's hint (`day_math.short_break`):** worked time over 5:30, 7:00, 9:00 («longer than») against 15, 30, 60
  minutes of stamped gaps and breaks taken, a paid one too. None while anybody is present. It blocks and adds nothing.
- **The routes** (`my-stamp`, `people/{id}/days`, `people/{id}/presences`, `presences/{id}/corrections`,
  `people/{id}/days/{day}/breaks/{id}`) open to the person,
  the superior and a manager; anybody else, staff and a support session get 404. Every write by hand answers the whole day.
- **The button (`StampControl`; the desktop's top bar, left of «+ Neu»):** drawn from `my-stamp`, asked live on focus and after a stamp,
  as a background request and by no timer; never for staff or without `own_time`. An open presence of an earlier day is
  no «Gehen». A button that has just turned takes no press for two seconds, so no double tap stamps the other way. A stamp carries no
  Idempotency-Key: a second «Kommen» finds the first, a «Gehen» names its presence. It is the kit's
  `leadingAction` (`Topbar`), measured, no width of a word written down: its room comes off the search, never off the
  breadcrumb, which is cut no more than without the button (KAN-946; `topbarBreadcrumb.layout.ts`).
- **On the phone (`shape="phone"`, `StampPhoneButton`)** it is the first thing on `/workshop` (Z.12) and `/my-time` (Z.13), the first screen of
  everybody else (`shared/PhoneStart.tsx`, `ui-shell.md`). `source` is the device a finger or a mouse works (`isTouchDevice`), never the
  screen. Below it «Heute» (`PhoneToday`), for who stamps only: the working time of today, and in `/my-time` the times, the sum and
  the buttons too; there `StampMissing` lists the days whose «Gehen» is missing, as the phone has no week.
- **After «Kommen», which is written first (`AfterStampDialogs`):** the notice on what is recorded, once per person, kept by
  «Verstanden» alone; then each missing «Gehen», the latest first. No time is proposed. Their texts are the shell's: every screen can show them.
- **«Meine Zeit» (`TodayBar`, `WeekTable`):** which buttons a day has, and whether they ask for a reason, is its `may`; no
  screen adds minutes. `?day=` opens a day in its week, `?from=` and `?view=month` the period. Today is read again each
  minute as a background request and says as of when; it shows no difference before it is over. A Saturday or Sunday with nothing to say or do is
  left out. Every time written by hand stands in «Notiz» with the one before, who, when and the reason.
- **The breaks on a screen (`DayBreaks.tsx`, KAN-1878):** only those with `minutes` or marked «nicht gemacht»; one ahead or stamped
  out for is none. Every button is the break's `may.mark`. In the line of today a break is grey, hatched as far as it was taken
  while present. «Pause nicht gemacht» there is one tap, with several breaks a menu, and never undoes: «Doch gemacht» is in the
  column «Pausen» and on the phone. Who marked it and when, and the Labour Act's hint with both figures, stand in «Notiz»
  (`DayNotes`); `/workshop` shows neither. Verwaltung › Pausen says that a change holds from today.
