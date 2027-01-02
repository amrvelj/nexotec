---
paths:
  - "app/aftersales/**"
  - "alembic/versions/aftersales/**"
  - "tests/aftersales/**"
  - "frontend/apps/dms/src/modules/aftersales/**"
  - "frontend/apps/dms/src/modules/admin/pages/ServicePackagesPage*"
  - "frontend/apps/dms/src/modules/admin/components/serviceCatalogue/**"
---
<!-- Maintainer note. Split out of aftersales.md by KAN-875 (drift audit 2026-11-30, the byte budget):
the order in the planner (KAN-812) and the technician's clock (KAN-814), summarising the Aftersales PRD
page «Build slice 1 - the order backbone» https://app.notion.com/p/4223e79334dd81d8b83bc1fbf4376c74,
sections 3.3, 3.5, 3.8, 3.9. The slice page is binding; read the section behind a line before building.
Last verified against main@e3ef324 (2026-12-21). -->

# Aftersales: the order in the planner, the clock

- **The order in the planner (KAN-812; section 3.8, 3.9; decisions 12, 17, 18, 323).** `service_order`
  holds `drop_off_at`/`pick_up_at` and its slots' planning ids — **one fact** (decision 12): `PUT
  /service-orders/{id}/appointment/{drop_off|pick_up}` (`services/appointment.py`) books or moves the slot
  **planning first** on a session of its own under the order's row lock, then the order; the compensation
  releases a booked slot or moves a moved one back. Work: `POST …/jobs/{jobId}/bookings`
  (`services/order_work.py`), the order's car always (decision 17); a declined or stopped job refuses
  (`service_order_job_not_bookable`). Planner refusals and warnings come back unchanged. **The projection**
  `service_order_booking` (`services/order_bookings.py`, one writer, a newer `version` wins) is fed by the
  order's own calls and by the consumers `aftersales.order_bookings_on_{booked,moved,released,
  marked_for_replanning}` (`services/planner_follow.py`): a slot moved on the planner page moves the
  order's time — an open order's only (history `service_order_slot_followed`, no actor). Outside the order's
  own write a booking goes through `workshop_status.apply_bookings`: without a live drop-off or work the order is
  `not_planned`, a pick-up alone does not count; cancelled before the car came, it has no status (KAN-950). Keys: the request's
  intent (order version, the slot's version, a digest); a replay that answers a slot released or moved back
  by an earlier compensation books or moves again under a key of its own, and each undo is keyed by the
  booking and version it undoes. **Releases** (`services/booking_releases.py`):
  decline, delete or stop of a job releases its work not started (check 20), cancel and no-show every
  booking (check 10); decided as `service_order_booking_release` rows in the order's transaction,
  carried out after its commit each on its own session, the rest by the daily
  `aftersales.booking_releases`. **«Nicht erschienen»** is `service_order_no_show` (decision 323; `POST
  …/no-show`, 409 `service_order_no_show_too_early` before the drop-off time, `…_car_here`, `…_already_marked`,
  `…_no_appointment`), ended by a new drop-off date, the reception or the cancellation (`no_shows.end_open`).
  «Verspätet», «Abholung gefährdet», «Abholung überfällig» and «fertig laut Plan» are worked out on read
  (`appointment.marks`), never stored; D1's chips (`service_order.CHIPS`; read the list there — `in_workshop` is every order whose stay has
  not departed, any state, KAN-1248); `arriving_today` and `pick_up_today` ask the times.
- **The clock (KAN-814, ADR-240; section 3.5, table 3.3; rulings 28, 46, 48; decisions 54, 56).**
  `service_order_clock`: order, job, position, the person (three-column pattern, refreshed by
  `aftersales.order_labels`), started, stopped, `stop_cause` (`by_person`, `next_start`, `position_done`,
  `job_stopped`, `added_at_desk`) and the **counted-time factor taken at the start** from `planning.public.person_of_user`
  (ruling 46; none → counted = clocked; `clocks.counted_minutes`). **One running clock per person and
  Betrieb**: the partial unique index `uq_service_order_clock_running_person`. `services/clocks.py`: start
  refuses a frozen order, a stopped job, a job not accepted, a text, a done position, a car not here (check
  26); his clock elsewhere stops at that instant, named (check 27). **Locks: the person's advisory lock, then
  the orders' rows in id order** — start, stop, a correction take the person's lock; the desk's paths that
  end clocks (`work_guard.stop_clocks_on_job`, «done») hold the order's row only. A clock is its own record:
  start and stop **do not move the order's version** and write no history row — except that more time clocked
  sets a chosen time to bill aside, named in the history (`service_order_bill_time_clocked`, KAN-895, ADR-344,
  `aftersales-billing.md`); the workshop status is refreshed. «Done» (`PositionState.DONE`, `done_at`/`done_by`) ends every clock on the position, a
  colleague's only once confirmed (409 `service_order_position_colleague_clocked`, check 28); «open again»
  until frozen (check 29); both take the order's If-Match. «Done» states `aftersales.service_order_position.done`
  (`people`: the clocks it ended) in its transaction; platform tells the colleagues (ADR-172). A done position
  is not changed or deleted (`service_order_position_done`). A stopped job's labour no longer counts for «work
  done» (KAN-870; Anto, 2026-11-29). `work_guard` reads the clocks (checks 6–9 end to end). API
  `api/workshop.py` under `/technician/…`, matrix row `workshop_clock` (technician, the manager), money-free
  schemas `schemas/workshop.py` (check 25 walks them; the money rows exclude him, KAN-869).
  A job's first start that day moves the planner (2c), its last labour «done» ends its work there (2d;
  `planning-work-follow.md`); corrections (3): `aftersales-clock-corrections.md`. **The desk finishes for a technician** (KAN-1005, ruling 211, checks 50, 51): `POST /service-orders/{id}/positions/{pid}/done-for` (If-Match; `userId`, `reason`) is «done» with `done_by` = him and `done_recorded_by`/`_label`/`done_reason`; `POST /service-orders/{id}/clocks` adds a stopped clock `added_at_desk` with `recorded_*` (a correction's refusals, a job not accepted, and the whole span within one stay — `service_order_clock_outside_stay`, ADR-318; no planner follow; time to bill reopened); he is told (`…_position_done_for`, `…_clock_added`).
- **The phone's reads (KAN-814 part 4a; P1, criterion 1; `services/technician_day.py`).** `GET /technician/today`:
  his running clock and his jobs of today — work bookings of today holding his planner person, read from the
  projection `service_order_booking` (never from planning), plus the jobs he clocked today and the one his clock
  runs on; planned first. `GET /technician/jobs?q=`: the jobs of the cars in the house (a running stay, an open
  order) whose order number or current plate contains `q` (two letters at least). **Plates** on every card and
  job, the car in the house or not, whatever the order's state, through `vehicle.public.current_plates` in the
  caller's group's register — a plain read (ADR-361, KAN-1129 PR-4c); the search alone stays with the cars in the house,
  matching their plates and the order numbers; P2's `GET /technician/jobs/{id}` carries the plate, start, stop and «done» do not;
  every P2 read carries `failedCheck` (KAN-888: the order's failed check while the fail is open, its note in full).
- **The phone's screens (KAN-814 part 4b; P1, P2).** `/workshop` (P1, `pages/WorkshopMyDayPage.tsx`) and
  `/workshop/jobs/:jobId` (P2, `pages/WorkshopJobPage.tsx`) under the kit's `PhoneShell` (`ui-shell.md`), behind the
  module switch; one Start/Stop per labour position (clocks are per position), «Fertig» asks first naming the
  colleague (check 28), his clocks of today with «Korrigieren». «Fertig» and «Wieder öffnen» take turns, one at a time
  for all jobs of the order, whose one version they carry; Start and Stop never wait (KAN-1690, ADR-467, `phone/useOrderChange.ts`); one nobody answered frees them once the job is read again (KAN-1719).
  A change is a mutation of the app's cache naming its button and job (`phone/jobChanges.ts`), never page state: a refusal, an unanswered one and
  a question about a colleague left open show on whichever phone screen he is by then (`usePhoneNotice`), until closed or the job's next change (KAN-1702, ADR-505). The job's positions carry everybody's
  `clockedMinutes`/`countedMinutes` («gestempelt», «angerechnet»). On top of P1 stand worktime's `StampControl` and `PhoneToday` (KAN-1876).
  Reads refetch on focus and after his own actions, never on a timer, the search after a 400 ms pause. The workshop notifications
  link to `/workshop/jobs/{jobId}`. The desk's D3 «Arbeit & Zeit» (4c, `WorkTimeTab.tsx`): per labour position the
  offered time in its unit and everybody's clocks in hours and minutes with the factor taken at the start
  (the desk-only `OrderClockRead.countedTimeFactor` — the phone's Decimals stay times, check 25) and every correction kept beneath its clock; D21 on a stopped clock (`service_orders`
  write, not frozen). The history names «done», «open again» and a correction.
