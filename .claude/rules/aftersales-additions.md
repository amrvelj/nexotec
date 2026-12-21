---
paths:
  - "app/aftersales/services/additions.py"
  - "app/aftersales/services/positions.py"
  - "app/aftersales/services/service_packages.py"
  - "app/aftersales/services/answers.py"
  - "tests/aftersales/test_kan1005_additions.py"
  - "frontend/apps/dms/src/modules/aftersales/components/order-detail/Additions*"
  - "frontend/apps/dms/src/modules/aftersales/jobTitle.ts"
  - "alembic/versions/aftersales/*_kan1005_additions.py"
---
<!-- Maintainer note. KAN-1005 PR-6 (AS2-11 criteria 4–7); «Build slice 2 - parts, and the limit» v1.1, section 3.7
https://app.notion.com/p/42b3e79334dd81feb743de0899e0f593; ruling 188 (D3 = A), Anto's D4 = B and follow-up A
(2026-12-09); decision 166; ADR-332. Split out of aftersales.md (its byte budget). Last verified against main@e3ef324 (2026-12-21). -->

# Aftersales: the addition to an accepted job (KAN-1005 PR-6, ADR-332)

- **Slice 1's reset is gone** (ruling 30, check 5; `follow_amount` deleted): a change to a job accepted **with a
  price** never puts it back to waiting. Jobs that waited again before PR-6 stay in older orders and read as before.
- **One function, in CHF** (`services/additions.py::additions_of`, decision 166, D4 and its follow-up A): a line's total now against
  what the customer agreed to (`agreed_lines`: the line kept with his last yes, or a copy of it he accepted since —
  its answer line names it, `replaces_position_id`). Unit price and quantity alone decide nothing. Worked out each
  time, never stored; it reads no limit (AS2-09 brings O8/O9). A new priced line counts in full.
- **«Ergänzung n»** (check 136; `addition_of_job_id`, `addition_number` per order, never reused — deleting or
  emptying one marks it removed): a new priced line goes onto it as its own line. A changed line costing more than
  agreed (more hours, a higher price, or both, check 143) is asked **as a whole**: the line goes back to what it was,
  a copy with the new figures (`service_order_position.replaces_position_id`) waits there; a second change updates
  the copy. A yes moves the copy's figures onto the line in place (clocks and «done» stay, a chosen time to bill is
  reopened) and the copy goes (`take_over_on_yes`); a no leaves the line. Taken over, the change is the line's: a later no or stop of
  that «Ergänzung» acts on its own lines (ruling 48), with none left it is refused (`…_addition_taken_over`); the copy
  edited to no more than what was agreed for its line is refused (`…_addition_not_more`). Only a money field moves a line onto the «Ergänzung»; a text or «Prüfung
  nötig» edit follows on the open copy. Changed back to no more than agreed, the line deleted, or its job
  declined, stopped or removed withdraws an open copy. «+CHF x mehr als angenommen» (`replacesMoreGross`,
  `additionMore`) and the copy's refusal measure against what was agreed (`agreed_line`: the exact kept line, from the
  answers the read holds; summed by the one money calculation); «Noch offen» against the line as it counts now, a chosen time to bill included (what the yes changes). The SPA composes «Ergänzung n: <name>»
  (`modules/aftersales/jobTitle.ts`, `Additions.tsx`) — on the phone (P1's card, P2, the running banner) and «Verrechnung» too,
  from `jobAdditionNumber` beside `jobName` (KAN-1104), and the staff notifications of a stop, a «done», a release (KAN-1121: the facts and the notification's parameters carry it; a fact or notification from before reads the plain name); the package's lines keep `jobAdditionNumber` beside `jobName`, never a
  composed text (a version made before has no such key). The planner's work booking keeps n as `job_addition_number` beside
  its plain label (`planning.public.LabelledJob`, ADR-345); the planner composes `planner.booking.additionJob`. A change asked moves the order's version (ADR-224).
- **Paying less never resets** (check 142); a job accepted without a price takes positions directly (check 150).
