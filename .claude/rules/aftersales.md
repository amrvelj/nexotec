---
paths:
  - "app/aftersales/**"
  - "alembic/versions/aftersales/**"
  - "tests/aftersales/**"
  - "frontend/apps/dms/src/modules/aftersales/**"
  - "frontend/apps/dms/src/pages/ServicePackagesPage*"
  - "frontend/apps/dms/src/components/serviceCatalogue/**"
---
<!-- Maintainer note. ADR-211 to ADR-215 (KAN-804, 2026-11-24), ADR-276, ADR-278, ADR-302. Summarises the Aftersales PRD page
«Build slice 1 - the order backbone» (version 0.4, approved by Anto 2026-11-24)
https://app.notion.com/p/4223e79334dd81d8b83bc1fbf4376c74 and «Architecture decisions of slice 1»
https://app.notion.com/p/4223e79334dd816e941bf780af822854. The slice page is binding; read the section
behind a line before building against it. Its tickets: KAN-804 to KAN-818.
Last verified against main@ddd3bda (2026-12-07). -->

# Aftersales (workshop orders)

- **`aftersales` holds the workshop order (`services/service_order.py`); Parts, its checks:
  `parts.md`, `tests/aftersales_slice2_checks.py`.** Slice 1 is one
  road: an order for a customer's car, jobs and positions, the customer's yes at the desk, the work
  planned, «Fahrzeug ist da», the technician's clock, the quality check, «Rechnungsbereit», the
  handover. Parts, offers and the customer's page, findings, other payers, internal orders and
  counter sales are later slices (section 2) — do not build them in; the desk's answer and its lines are built.
- **The answer keeps its lines** (KAN-1005; ADR-276, ADR-278, ADR-302): each answer copies the job's lines
  (`service_order_job_answer_line`); answer and lines are refused UPDATE/DELETE by a Postgres trigger
  (`app/core/append_only.py`). Deleting a job with an answer marks it removed (`removed_at`/`removed_by`; its
  positions go); every read of jobs carries `live_job()`; D3 lists it under «Entfernte Gruppen» (`removedJobs`).
- **The addition replaces slice 1's reset** (KAN-1005 PR-6; ruling 188, D3 = A; ADR-332; `services/additions.py`): a change to a
  job accepted **with a price** never resets it. A new priced line, or the quantity above the answered one, goes onto the job's
  «Ergänzung n» (`addition_of_job_id`/`addition_number`, per order, never reused — deleting one marks it removed), which alone
  waits (check 136); a higher unit price is a «Preisänderung» (`service_order_price_change` + `_answer`, append-only): the line
  keeps the accepted price until `POST …/price-changes/{id}/answer` says yes (check 143); anything lower is applied as typed (142);
  a job accepted without a price takes positions directly (150). `follow_amount` is gone; old waiting jobs still read as before.
- **Money (ADR-212, ADR-215).** A workshop order shows **net and gross per position and one VAT line
  per payer** (Anto's ruling 4) — ADR-057's gross-only rule is for vehicle sales. Totals come from the
  one money calculation in `app/core` (KAN-807): per payer the net sum, VAT once on the sum, rounded to
  the Rappen, then the Betrieb's cash rounding as its own line «Rundung»; VAT is never changed by the
  rounding. A typed price leads: typed net, gross follows; typed gross, net follows; the saved price is
  the typed one, up to four decimals per unit. Only `aftersales` and `parts` declare a net amount
  (`test_net_line_only_where_ruled.py`; ADR-287 adds `finance`). **There is no `vatTreatment`** here either.
- **Labour (ruling 183, section 10).** A labour amount is **hours × the hourly rate**, whatever unit
  the Betrieb shows (hours, or work units AW with its work units per hour); a rate per work unit is
  shown and never calculated with. A position keeps the unit and the AW-per-hour it was entered with.
  Rates are Platform master data (D-A-19, KAN-806): Aftersales asks «which rate applies here»
  (agreed rate with the invoice recipient first, else the category rate at the order's location on
  the order's date) and keeps the source.
- **The stay of the car (ADR-213, Decision C).** `aftersales` owns a «stay»: one presence of a car at
  a Betrieb, arrival and departure. Orders point to a stay; one running stay per car and Betrieb; a
  second order for a car in the house joins its stay. **Every departure, whichever screen records
  it, is one service function** that checks the stay's orders and the time against the arrival (later
  also the «nicht verkehrssicher» mark, which is aftersales data per vehicle and Betrieb, never a
  field of the shared vehicle record). The **workshop status is worked out** from the stay, the
  clocks, the positions and the check — never set by hand, never a reception field or a status
  column on the order; lists read a projection of it. The mileage read at arrival or departure goes
  to `vehicle` as an odometer reading through an event (source «service visit»).
- **Settings (ADR-214, Decision D).** Aftersales declares its settings in Platform's settings store
  (KAN-805) and reads them through `platform.public`, naming the Betrieb and the location; it owns no
  settings table (A-RULE-0). Lists and rules (labour rates, the service catalogue) are data of their
  area, not settings.
- **Planning (ADR-211).** Bookings, blocks and the overlap rule are `planning`'s (`planning.md`);
  Aftersales calls `planning.public` and keeps «neu einplanen» from planning's events.
- **The order in the planner and the technician's clock** (KAN-812, KAN-814): `aftersales-planner-clock.md`.
- **«Rechnungsbereit»** (KAN-816; the review, the time to bill, the terms, the package, the fact): `aftersales-billing.md`.
- **The order is the aggregate** (ADR-224): only `service_order` carries a version (of the order, its jobs and positions); every change to a job or
  position takes the order's If-Match and answers the whole order, deletes included (200, never 204). A client
  sends the time unit it showed; another unit in force is 409 `service_order_time_unit_changed`, never
  relabelled (ADR-226). Every audit row of the order, its jobs and positions is written against the order's
  id, so `GET …/history` is one audit read, open with `service_orders` (ADR-227).
- **A car before its VIN** (ADR-242, ruling 185; KAN-862): the order and stay name a `record` configuration with
  the plate, no vehicle-mdm record before the VIN; «VIN fehlt»; no clock, «done» or «Rechnungsbereit» before it —
  `aftersales-car-before-vin.md`.
- **The car leaves** (KAN-817; the handover, «Fahrzeug geht: festhalten», the one gate): `aftersales-departure.md`.
- **One running stay per car and Betrieb** is also the partial unique index `uq_service_stay_running_vehicle`
  (refused first as `service_stay_car_already_here`). A write that begins or joins a stay locks the car's
  merge lock, then its stay lock, then the stay's orders in id order, read afresh (ADR-237).
- **The responsible advisor (KAN-866)** is Sales' seller rule (`services/advisor.py`): the creator, the
  order's PATCH `advisorUserId` (open orders, 422 `service_order_advisor_not_acting`), D1's column and chip
  `unassigned`; the provider's group `orders` hands a leaver's open orders over. A decline, delete or stop
  that releases bookings tells the advisor (`…booking_release.decided`, ADR-172), never about their own change.
- **The quality check (KAN-815; section 3.6, D10; `services/quality_checks.py`).** `service_order_quality_check`,
  append-only (passed, the note — required on a fail —, who with the name frozen, when); `POST
  /service-orders/{id}/quality-checks` (row `service_orders`, If-Match, history `service_order_quality_checked`), refused
  frozen, `…_check_work_not_done`, `…_check_not_needed`, `…_check_passed_holds` (no further check while a pass holds;
  KAN-880, Anto B), and for anybody with a clock entry on the order
  (`service_order_checker_clocked`, ruling 43: the clocks, never a role). «Prüfung nötig» is `checkNeeded` on a labour
  position (D13). The status reads the latest check that **still holds** — no recorded acceptance, clock start or labour
  done after it (decision 84): passed → checked, failed → in work whatever the labour says; the next check waits for
  work done again, or a stop or no on a job it judged (`judged_job_ids`, ADR-244); none while a clock runs. Labour
  done on a job waiting again keeps its «Prüfung nötig» (`labour_to_check`). «Kontrolle nicht bestanden» = a fail still open (KAN-891, Anto Q3 A):
  the latest check failed and a job it judged, neither declined nor stopped, still has labour with «Prüfung nötig»
  (`workshop_status.fail_positions`, stored by `refresh` in the projection beside the status, read as
  `ServiceOrder.quality_check_failed`, D1 column `qualityCheckFailed`). Only a pass or the customer's no or stop on that work
  ends it: «Prüfung nötig» on those positions is not unticked, nor the position or its job deleted (409
  `service_order_check_failed_open`). A fail states
  `aftersales.service_order_quality_check.failed` (`people`: everyone who clocked; `jobs`: the job each opens on the
  phone — his latest clocked job among those the check judged, else his latest, one for every person, KAN-888); platform
  tells them (ADR-172). P2 (`WorkshopJobRead.failedCheck`, KAN-888) shows the check while the fail is open (the mark;
  Anto, KAN-888 A): the note in full, who, when — through his clock and the wait for the new check. D10 (`WorkTab.tsx`) sits below «Arbeit & Zeit»'s clocks (`WorkTimeTab.tsx`).
- **States and refusals** are the slice page's section 3 tables (order, job and answer, position,
  stay, clock, check, «Rechnungsbereit», booking); a refusal says why in one sentence. Its checks
  (section 7) are the acceptance tests: a ticket cites its checks by number.
- **«Blocked» (check 2) is the contact's «Gesperrt»** (`ContactRef.blocked`; Anto, 2026-11-26, KAN-810
  Q1 option 1), refusing an order's contact or invoice recipient — never the credit block, which only
  makes payment «at pick-up» (3.7, check 38). Fixed-price labour is always typed (Q2, option 4).
- **Who may do what** (ruling 180): every decision at the desk is open to the role `aftersales`; the
  technician has what is on their phone (no prices: not the money rows, decision 7); the manager has everything.
  Every screen sits behind the `aftersales` module switch (off → 404 for everybody).
- **An order follows a merge** (KAN-837, `services/order_references.py`): `aftersales.contact_merged` and
  `aftersales.vehicle_merged` move every order naming the duplicate (any state; prices untouched, ruling 178),
  audited, with the survivor's name; a vehicle merge moves the car's stays too, two running stays of one
  Betrieb becoming one (the survivor's holds the orders). Creating an order and
  changing its people take the contact's or car's merge lock before reading it.
- A billing category exists on every job from the first day, with one value («customer»); later
  slices add values, not a field. A service-catalogue package is **copied** onto a job, never linked.
- **The service catalogue (KAN-818, section 3.10; `services/service_packages.py`).** `service_package`
  (name + `name_translations`, ruling 176; active/inactive, never deleted; the version-carrying
  aggregate, a change is a PUT of the whole package with If-Match) and `service_package_position`
  (labour: a fixed time with its unit and AW-per-hour as typed, O18/O19 of the Betrieb, a labour
  category by the three-column pattern refreshed nightly by `aftersales.package_labels`, «check
  needed»; or text). Names unique per Betrieb, case ignored. API `api/service_packages.py` under
  `/dealerships/{id}/aftersales/service-packages`, matrix row `service_packages` (aftersales reads,
  the manager writes), counted as Dealer Administration by the session guard; screen
  `/administration/workshop/service-catalogue`. «From the catalogue» is `POST /service-orders/{id}/jobs/{jobId}/service-packages`
  (If-Match on the order): labour lands as labour by time with the package's time and unit, priced by
  `positions.propose_rate` (check 11), `check_needed` copied onto `service_order_position`; whole or not
  at all (`service_package_labour_rate_missing`); an inactive package 409 `service_package_inactive`; the order's version
  moves once per copy. D13's third choice «Aus dem Katalog» (`PositionDialog`) lists `?active=true` and calls it.
  Nothing on a workshop position names the package (check 45); the history row names it. Copied from a
  sister Betrieb by `ServiceCatalogueCopier` through `app.core.configuration_copy` (its own session,
  ADR-047, ADR-236), after platform's subsets: a category or O18/O19 arriving in the same copy counts
  (KAN-863, ADR-241). A copy never reactivates a package the target set inactive (`package_inactive_here`). Nexotec ships no package (ruling 174).
