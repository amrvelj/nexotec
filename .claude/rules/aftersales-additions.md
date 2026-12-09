---
paths:
  - "app/aftersales/services/additions.py"
  - "app/aftersales/models/price_change.py"
  - "app/aftersales/services/positions.py"
  - "app/aftersales/services/service_packages.py"
  - "app/aftersales/services/answers.py"
  - "tests/aftersales/test_kan1005_additions.py"
  - "frontend/apps/dms/src/modules/aftersales/components/order-detail/Additions*"
---
<!-- Maintainer note. KAN-1005 PR-6 (AS2-11 criteria 4–7); «Build slice 2 - parts, and the limit» v1.1, section 3.7
https://app.notion.com/p/42b3e79334dd81feb743de0899e0f593; ruling 188 (D3 = A), ruling 101, decision 166/167; ADR-332.
Split out of aftersales.md (its byte budget). Last verified against this branch, 2026-12-09. -->

# Aftersales: the addition to an accepted job, «Preisänderung» (KAN-1005 PR-6, ADR-332)

- **Slice 1's reset is gone** (ruling 30, check 5; `follow_amount` deleted): a change to a job accepted **with a
  price** never puts it back to waiting. Jobs that waited again before PR-6 stay in older orders and read as before.
- **One function** (`services/additions.py::additions_of`, decision 166): a line against what the customer agreed to
  (`agreed_lines`: the hours kept with his last yes, the price of that yes or of a «Preisänderung» he accepted since) —
  never against the line's last figure. Worked out each time, never stored; it reads no limit (AS2-09 brings O8/O9).
- **An asked addition is its own job** (check 136): a new priced line, or the quantity above the answered one, goes onto
  the job's «Ergänzung n» (`addition_of_job_id`, `addition_number` per order; deleting one marks it removed, so a
  number is never reused), which alone waits. A second addition joins the open one. The SPA composes «Ergänzung n:
  <name>» (`Additions.tsx::jobTitle`); the job keeps the accepted job's name. A text stays on the job.
- **Paying less never resets** (check 142); a job accepted without a price takes positions directly (check 150).
- **«Preisänderung»** (check 143): a price above the agreed one leaves the line at the agreed price (so every money
  read bills it, check 14) and writes `service_order_price_change`; what became of it is
  `service_order_price_change_answer` (accepted · declined · withdrawn), both append-only (ADR-276). `POST
  /service-orders/{id}/price-changes/{pcId}/answer` (If-Match; result, channel, note — required on a no). A yes
  copies the new price; a price typed again at or below the agreed one, another raise, the line deleted, or its job
  declined, stopped or removed withdraws an open item; the same raise typed again keeps it (an extra quantity in that
  edit is asked at the typed price). An open item on a live, accepted, unstopped job stops «Rechnungsbereit» (`…_billing_price_change_open`).
  A raise moves the order's version even when the line is left as it was (ADR-224).
