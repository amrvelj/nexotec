---
paths:
  - "app/aftersales/services/clock_corrections.py"
  - "app/aftersales/api/order_clocks.py"
  - "tests/aftersales/test_kan814_clock_corrections.py"
  - "frontend/apps/dms/src/modules/aftersales/components/CorrectClockDialog.tsx"
  - "frontend/apps/dms/src/modules/aftersales/components/order-detail/WorkTimeTab*"
---
<!-- Maintainer note. KAN-814 part 3a; section 3.5 (table «Clock entry»), decision 81, checks 30, 31, 42 of
«Build slice 1 - the order backbone» https://app.notion.com/p/4223e79334dd81d8b83bc1fbf4376c74; ADR-243.
Split out of `aftersales.md` for its byte budget; the clock itself: `aftersales-planner-clock.md`. Last verified against main@e3ef324 (2026-12-21). -->

# Correcting a clock (KAN-814 part 3)

- **Who:** the person his own **stopped** clock of today on the phone (`POST /technician/clocks/{id}/corrections`,
  row `workshop_clock`; another's is 404, check 42), a reason only when the time gets longer (check 30); the desk any
  stopped clock of the order, always with a reason (`POST /service-orders/{id}/clocks/{clockId}/corrections`, row
  `service_orders`: the role `aftersales` and the manager, never a technician-only user). The desk reads every clock
  of the order with its corrections: `GET /service-orders/{id}/clocks` (D3 «Arbeit & Zeit»; `api/order_clocks.py`).
- **The record:** `service_order_clock_correction` (chain `0f78279d55ef`), append-only — old and new start and end,
  the reason, `by_desk`, who with the name frozen, when (check 31: the old value, the name and the time stay). The
  clock takes the new times; the order's version does not move and no If-Match is taken (a clock is its own
  unversioned record; the exemption is listed in `test_versioned_mutations_take_if_match.py`) — instead the body
  names the times the screen showed (`expectedStartedAt`/`expectedStoppedAt`, 409 `service_order_clock_changed` when
  corrected meanwhile; compared to the millisecond, a browser's `Date` precision). Every time carries its zone (`AwareDatetime`; without one a 422). The order's history gets
  `service_order_clock_corrected` (audit, no version step, as a no-show's end); a desk user no longer acting is
  `service_order_clock_corrector_not_acting`.
- **Refused** (`services/clock_corrections.py`, table 3.5): a running clock (`service_order_clock_running`), the
  frozen order, an end not after the start, an end in the future, unchanged times, a start outside the car's stays
  (`…_before_arrival` — the desk's refusal in the table, applied to the phone too, as no clock starts before the car
  is here, check 26), an overlap with another clock of the same person, a running one included (`…_overlap`,
  naming the order); on the phone also another day (`…_another_day`: the clock and both new times must be today,
  Europe/Zurich).
- **Locks:** the person's advisory lock, the order's row, then the clock FOR UPDATE — the order of a start — and
  only then his other clocks are read, so two clocks of one person never overlap (check 31).
- **The person is told** (part 3b, ADR-172): every correction states `aftersales.service_order_clock.corrected` (entity
  the clock; old and new times, the person, who, `byDesk`) in its own transaction; platform's
  `…_on_workshop_clock_corrected` raises `assignment.workshop_clock_corrected` for the clock's person when somebody else
  corrected it. «Unchanged» and «longer» are judged to the millisecond, as the shown times are.
- The phone's «Korrigieren» is P2's (part 4b) and the desk's is D21 on D3 «Arbeit & Zeit» and «Abschluss» (part 4c,
  `order-detail/WorkTimeTab.tsx`): one `components/CorrectClockDialog.tsx`. At the desk the reason is required and
  each time has its date (a clock of any day; the tab names each clock's day); on the phone times only, today's.
  An unchanged date and time go back as the exact instant, a changed one is read on its date in Zurich. A stopped
  clock only (the click dummy draws a running one — table 3.5 wins): on a running clock or a frozen order the desk's
  «Korrigieren» is disabled with the reason (ADR-061), hidden only from a role that may not write. This notification links to the phone's job screen `/workshop/jobs/{jobId}`.
- Decision 81: a correction reopens the choice of the position's time to bill (`billing.reopen_after_correction`,
  KAN-816; `timeToBillReopened` in the history row) — `aftersales-billing.md`.
