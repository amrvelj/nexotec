---
paths:
  - "app/aftersales/services/billing.py"
  - "app/aftersales/services/billing_settings.py"
  - "app/aftersales/models/service_billing.py"
  - "app/aftersales/api/billing.py"
  - "app/aftersales/schemas/billing.py"
  - "tests/aftersales/test_kan816_ready_for_billing.py"
  - "frontend/apps/dms/src/modules/aftersales/components/order-closing/**"
  - "frontend/apps/dms/src/modules/aftersales/components/order-detail/BillingTerms*"
  - "frontend/apps/dms/src/modules/aftersales/pages/ServiceOrderClosingPage*"
  - "app/aftersales/services/billing_package.py"
  - "app/aftersales/services/bill_time_reopen.py"
  - "tests/aftersales/test_kan964_*.py"
  - "tests/aftersales/test_kan895_*.py"
  - "tests/aftersales/test_kan1646_*.py"
  - "tests/aftersales/test_kan1653_replace_time_to_bill.py"
  - "frontend/apps/dms/src/modules/aftersales/orderTurns.ts"
  - "frontend/apps/dms/src/modules/aftersales/pages/ServiceOrderDetailPage*"
---
<!-- Maintainer note. KAN-816 (AS1-13); sections 3.1, 3.3 and 3.7 of «Build slice 1 - the order backbone»
https://app.notion.com/p/4223e79334dd81d8b83bc1fbf4376c74 (version 0.6), rulings 179, 185, 186; decisions 72, 74, 81.
Last verified against main@e3ef324 (2026-12-21). -->

# Aftersales: «Rechnungsbereit» (KAN-816, ADR-246; D11 on the page «Abschluss»)

- **One review** (`services/billing.py::_review`, read through `facts_of`): every stop and every warning at once,
  used by `GET /service-orders/{id}/billing` and by `POST …/ready-for-billing` (If-Match; 409
  `service_order_not_ready_for_billing`, `details.stops`: each `reason`, sentence, `jobIds`, `positionIds`). Stops
  (decision 72): `…_billing_no_job_accepted`, `_job_waits_for_answer`, `_stopped_hours_not_decided`, `_clock_running`,
  `_car_not_received`, `_work_not_done`, `_check_open` (the workshop status' own inputs, `workshop_status.inputs_for`),
  `_time_not_chosen`, and first `…_billing_vin_missing` (ruling 185, KAN-862: the order names no vehicle record yet). An invoice
  recipient without terms never stops (ruling 186). Warnings (check 36): `_counted_above_offered`,
  `_above_cost_ceiling`, `_job_without_position`. The SPA says a stop or warning by
  `serviceOrderBilling.reasons.<code>`.
- **The billed jobs are the accepted ones** (a stop «hours billed» stays accepted). **The time to bill**
  (`service_order_time_to_bill`, one per labour position by time; table 3.3): `counted`, `counted_before_fail`
  (the clocks cut at the latest failed check), `offered`, `typed` — the minutes are worked out by the server, the two
  counted ones rounded up to **O17** `aftersales.billing_step_minutes` (quiet: exact; `billing_settings.py`, check 43).
  A choice locks the position's time (`refuse_time_locked` in `positions.change_position`, 409
  `service_order_position_time_to_bill_chosen`) until reopened (`DELETE …/time-to-bill`, «Wahl öffnen»). A second choice is refused (`service_order_time_to_bill_chosen`) unless the `PUT` says
  `replace`: one transaction, so the new choice stands or the old one, and the history keeps both steps (KAN-1653, ADR-483). A clock correction reopens it
  in its own transaction (decision 81, `reopen_after_correction`, named in the correction's history row), and so does a
  yes taking over a changed line's figures (KAN-1005, `additions.take_over_on_yes`, `timeToBillReopened` in its history row). **More time clocked reopens it** (KAN-895, ruling 233; `services/bill_time_reopen.py`): a clock started on the
  position, or a running clock on it ended (his stop, his next start, «done», the customer's stop), sets the choice aside in
  that write — never refused, no version move — history `service_order_bill_time_clocked` («Angerechnete Zeit wieder offen
  — es wurde weiter gestempelt»). A unit change (hours ↔ AW, AW per hour) of a chosen position is refused like a quantity change. The choice
  moves the order's version and writes history; it never changes the position's offered time or the job's amount for
  the answer (ruling 30). An open position with nothing clocked has no time to bill yet (409
  `service_order_time_to_bill_nothing_clocked`; table 3.3 «done, or open with time clocked»); a done one may choose,
  and so may any position of a stopped job (it can be neither done nor deleted; else the order could never be billed).
- **Money**: a chosen time is the quantity the order counts — `order_money.position_line(…, billed_minutes=)`
  prices it in the order's read (`PositionRead.timeToBillMinutes`, its line, `order_totals`), in `billed_lines` and in
  the package, so order and package show one total (check 14); before the choice, the offered time (a preview).
  The times and the package's lines stand group by group, as «Positionen» does (`_group_by_group`, KAN-1646,
  ADR-481): a position's `sort_index` counts inside its group. A stored package keeps its order.
- **Terms** (`payment_terms`, decision 74): a Kreditsperre → `on_delivery` («Bei Abholung»), locked (409
  `service_order_payment_terms_locked`); else the order's `payment_terms`; else the invoice recipient's
  (`ContactRef.payment_terms`); else the Betrieb's `default_payment_terms_days` («aus Betriebsvorgabe»,
  `platform.public.get_dealership_payment_terms_days`). `PATCH …/billing-terms` sets `costCeiling` («Kostendach»,
  CHF incl. VAT) and `paymentTerms`; the history keeps who, when and before.
- **Confirming** stores `service_order_billing_package` (lines as JSON, VAT lines, net, VAT, total, «Rundung», the
  terms and their source; never changed), sets `ready_for_billing` with who and when (frozen: `refuse_frozen`,
  check 37) and states `aftersales.service_order.ready_for_billing` — the order's one payload shape (ADR-202) with
  `billingPackage`, `readyForBillingAt`, `readyForBillingBy` (null on the order's other facts). Nothing consumes it.
  No invoice, no number (Finance; a later slice).
- **One change at a time** (`orderTurns.ts`; «Abschluss» KAN-1686, the order page KAN-1689, ADR-484): a page of an order has one
  version, so every button that changes the order is held on `pending`, from the press until the new version is on screen (a reload
  too). The page provides its turns (`OrderTurnsContext`); a tab, card or dialog reads them (`useOrderTurns`) and sends with
  `takeTurn`, a change that answers the billing with `write` (`useOrderBilling`), which also waits for the new version's billing.
  The bar's main action is held with them, also while an early press has the page read again. Without it the user's own next press
  comes back as «in der Zwischenzeit geändert» (`order-changes-take-turns.test.ts`). «Kontrolle speichern» says beside itself that it
  waits; no answer moves a row of the times under the press that asked for it (KAN-1653: the refusal below them, the typed field kept;
  `e2e-layout/closingTimes.layout.ts`). A change nobody answered (KAN-1719, ADR-NEW-1719) says so at once and has the order read
  again (`usePageTurns`); the turn is free once it is read, and `OrderNotReadAgain` offers «Neu laden» when that fails too.
- **Versions and taking back** (KAN-964; ruling 207, ADR-278 (5)/(6), ADR-319, check 53): each «Rechnungsbereit» makes the
  order's next `version_number`; `POST …/ready-for-billing/take-back` (If-Match, `reason`) returns the order to accepted,
  the version stays with a `service_order_billing_withdrawal` row and `…service_order.ready_for_billing_taken_back` is
  stated; also after the car left (no second handover). 409 `service_order_not_released_for_billing`,
  `service_order_billing_invoiced` once `aftersales.public.record_invoice_issued` (Finance's call down) wrote
  `service_order_billing_invoice`. Package, withdrawal and invoice refuse UPDATE/DELETE (ADR-276). `BillingRead.packageVersions`.
- **The complete package** (KAN-964 criterion 7; ADR-278 (4), ADR-327; check 54; Anto D1 = A, D2 = A): each version keeps
  `work_date` (the Europe/Zurich day of the latest «done» or clock end of the billed work, else the «Rechnungsbereit» day;
  `billing_package.work_date_of`), the invoice recipient's address then (`contact.public.invoice_recipient`, one group-checked read of the contact, KAN-1098/1099: billing if usable, else
  domicile; neither → `invoice_recipient_address_kind = 'none'`, «keine Adresse», and the review warns
  `…_billing_recipient_without_address`), the car (`vehicle_id`, `vehicle_vin`; a record Vehicle cannot read is 409
  `…_billing_vehicle_record_missing`; `vehicle_mileage` = `billing_package.mileage_of`, the latest stay's departure reading, else
  its arrival reading; `vehicle_plate` through `vehicle.public.current_plate_for_billing_package` — a plain read, also
  after the car left (Anto's D4 = A, ADR-327; no audit row since ADR-361); `vehicle_plate_recorded` false on a version made before the
  plate was asked — «nicht festgehalten», not «ohne Kontrollschild». The plate value then travels in the package's facts
  (`…ready_for_billing`, `…_taken_back`) and the Betrieb's data export, as the copy shown on the order), and per line
  `quantity`/`unit`/`articleId`/`articleNumber`/`articleName`/`unitCost`/`cost`/`costMissing` (`billing_package.article_cost`, KAN-964 PR-4;
  null on labour and text; the read hides the cost without `parts_purchase_prices`, the Betrieb's read setting included; on the
  order's read `PositionRead.cost` and `OrderArticleRead.purchasePrice` are `WORKSHOP_FIGURE`, null under Werkstatt
  «ohne Preise» (KAN-872 PR-3, ADR-370)). A version made
  before reads `contents_recorded = false` with those fields null; nothing is filled in afterwards.
