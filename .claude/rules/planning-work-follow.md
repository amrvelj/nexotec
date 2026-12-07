---
paths:
  - "app/planning/services/work_follow.py"
  - "tests/planning/test_kan814_work_follow.py"
  - "app/aftersales/services/work_follows.py"
  - "tests/aftersales/test_kan814_follow_start.py"
  - "app/aftersales/services/work_ends.py"
  - "tests/aftersales/test_kan814_done_ends_booking.py"
---
<!-- Maintainer note. KAN-814 part 2b, ADR-243 (Target Architecture); decisions 43 and 85 of
«Build slice 1 - the order backbone» https://app.notion.com/p/4223e79334dd81d8b83bc1fbf4376c74 and Anto's
answers on KAN-814 (2026-11-28, 2026-11-29). Split out of `planning.md` for its byte budget.
Last verified against main@ddd3bda (2026-12-07). -->

# Planning follows the workshop (KAN-814 part 2b)

- `services/work_follow.py`,
  exported by `planning.public`, two writes that **never refuse** (each its own transaction under the booking lock,
  idempotent by key, planning's usual facts). `follow_work_start(user_id, reference, job, vehicle, started_at,
  offered_minutes_left)`: his work booking of today on the job **moves to the start** rounded down to O6, keeping its
  length (`moved`); from a shared booking only he leaves, getting his own at the same workplace (`split_out`); else
  he is **entered** at the car's workplace that day (the car's work holding the start, else the nearest) for the
  offered time left, rounded up, at least one step (`entered`); the car has no workplace that day → nothing
  (`not_planned`; Anto 2026-11-28, answer A), as with no active planner person, no O6 or a deactivated location at
  the workplace (the grid and the location are the workplace's, never the person's), a deactivated workplace or another
  location. What `book`/`move` would refuse is written and **marked**: a shape fault first (`resource_deactivated`,
  `resource_moved`, naming the resource), else the first refusal (`workplace_taken`, `car_at_another_workplace`,
  `person_twice_on_job`, naming the booking in the way); an unchanged mark keeps its «since» and writes no fact again; a desk's `blocked` or `outside_drop_off_pick_up` mark
  stays while the block still hits the moved booking or it still lies outside the slot (precedence: a shape fault, else
  a desk's still-true mark, else the first refusal — a marked booking keeps its first cause); a
  colleagues' booking he leaves drops a mark that named him; one version step per write; a warning — one entry past his hours too (Anto
  2026-11-29) — is kept **overruled by the clock start** (`planning_overruled_warning.basis` = `clock_start`, his
  name; PL2 says so). `end_work_of_job(reference_id, job_id, at)` (Anto 2026-11-29: the job's last labour position
  done): work running at `at` ends then, rounded up to its workplace's O6 (`at` itself without O6 — it never raises);
  work not started is released; work over is left; marks cleared. A retry sends the same body under its key (the
  caller derives the start and the offered time from its own record). Chain `c67a9b5d1f52`.
- **Only the first start of a job that day moves the booking** (Anto, 2026-11-29): coming back to the job later
  changes nothing in the planner. Planning never reads the clocks, so the caller (Aftersales, KAN-814 part 2c) calls
  `follow_work_start` only on the person's first clock of that job that day.
- **Aftersales' caller (part 2c, `app/aftersales/services/work_follows.py`).** `clocks.start` decides a
  `service_order_work_follow` row (chain `7f92f38ba5db`, unique per clock) in the clock's own transaction on the
  person's first clock of the job that Europe/Zurich day, freezing the start, the order's car and the offered time
  left (the job's labour positions' hours — fixed-price labour typed without a time offers none — less what has been
  clocked on it, never below nought). The route hands `carry_out` to a background task after its answer is built (the
  phone never waits; a replayed Idempotency-Key runs no handler, so nothing twice); it calls `follow_work_start` on its own session under
  the key `aftersales.work_follow:<row id>`, then stamps the row (`result`, `not_planned_because`, `booking_id`) and
  the order's projection in Aftersales' own transaction. A failure is counted on the row; the daily
  `aftersales.work_follows` (after `reconciliation.run_all`) retries rows pending over 5 minutes, and a StateCheck
  names one pending after a day. ADR-047 classifies `follow_work_start` own-commit.
- **Aftersales ends the job's work (part 2d, `app/aftersales/services/work_ends.py`).** `clocks.mark_done` decides a
  `service_order_work_end` row (chain `bfd2259f0632`) in the «done»'s own transaction when every labour position of
  the job is now done (an earlier position done changes nothing), freezing the done time and `done_by` (job and position
  are plain ids: a position opened again or a job not worked on may still be deleted). The «done» route queues
  `carry_out` after its answer: `end_work_of_job` under `aftersales.work_end:<row id>`, then the row (`bookings_ended`,
  `bookings_released`) and the order's projection are stamped in Aftersales' own transaction. «Open again» changes
  nothing in the planner; the next last «done» decides a new row. **Deleting** the job's last open labour position, the
  labour left all done, counts as that «done» (KAN-876, Anto's answer A): `work_ends.decide_on_delete` in the delete's
  transaction, the delete route carries it out; a job left with no labour position is not done. Repair `aftersales.work_ends`, a StateCheck after a
  day, ADR-047 own-commit, as for the follow.
