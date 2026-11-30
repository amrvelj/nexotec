---
paths:
  - "app/aftersales/**"
  - "app/parts/**"
---
<!-- Maintainer note. ADR-211 to ADR-215 (KAN-804, 2026-11-24). Summarises the Aftersales PRD page
«Build slice 1 - the order backbone» (version 0.4, approved by Anto 2026-11-24)
https://app.notion.com/p/4223e79334dd81d8b83bc1fbf4376c74 and «Architecture decisions of slice 1»
https://app.notion.com/p/4223e79334dd816e941bf780af822854. The slice page is binding; read the section
behind a line before building against it. Its tickets: KAN-804 to KAN-818.
Last verified against main@32ad509 (2026-11-25); the clock bullet against KAN-814 part 2d (2026-11-30). -->

# Aftersales (workshop orders) and Parts

- **`aftersales` holds the workshop order since KAN-810 (`services/service_order.py`); `parts` stays empty in slice 1.** The slice is one
  road: an order for a customer's car, jobs and positions, the customer's yes at the desk, the work
  planned, «Fahrzeug ist da», the technician's clock, the quality check, «Rechnungsbereit», the
  handover. Parts, offers and the customer's page, findings, other payers, internal orders and
  counter sales are later slices (section 2) — do not build them in.
- **Money (ADR-212, ADR-215).** A workshop order shows **net and gross per position and one VAT line
  per payer** (Anto's ruling 4) — ADR-057's gross-only rule is for vehicle sales. Totals come from the
  one money calculation in `app/core` (KAN-807): per payer the net sum, VAT once on the sum, rounded to
  the Rappen, then the Betrieb's cash rounding as its own line «Rundung»; VAT is never changed by the
  rounding. A typed price leads: typed net, gross follows; typed gross, net follows; the saved price is
  the typed one, up to four decimals per unit. `aftersales` and `parts` are the only contexts that may
  declare a net amount (`test_net_line_only_where_ruled.py`). **There is no `vatTreatment`** here either.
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
  order's time — an open order's only (history `service_order_slot_followed`, no actor). Keys: the request's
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
  (`appointment.marks`), never stored; D1's chips `arriving_today` and `pick_up_today` ask the times.
- **The clock (KAN-814; section 3.5, table 3.3; rulings 28, 46, 48; decisions 54, 56).**
  `service_order_clock`: order, job, position, the person (three-column pattern, refreshed by
  `aftersales.order_labels`), started, stopped, `stop_cause` (`by_person`, `next_start`, `position_done`,
  `job_stopped`) and the **counted-time factor taken at the start** from `planning.public.person_of_user`
  (ruling 46; none → counted = clocked; `clocks.counted_minutes`). **One running clock per person and
  Betrieb**: the partial unique index `uq_service_order_clock_running_person`. `services/clocks.py`: start
  refuses a frozen order, a stopped job, a job not accepted, a text, a done position, a car not here (check
  26); his clock elsewhere stops at that instant, named (check 27). **Locks: the person's advisory lock, then
  the orders' rows in id order** — only his own start and stop take the person's lock; the desk's paths that
  end clocks (`work_guard.stop_clocks_on_job`, «done») hold the order's row only. A clock is its own record:
  start and stop **do not move the order's version** and write no history row; the workshop status is
  refreshed. «Done» (`PositionState.DONE`, `done_at`/`done_by`) ends every clock on the position, a
  colleague's only once confirmed (409 `service_order_position_colleague_clocked`, check 28); «open again»
  until frozen (check 29); both take the order's If-Match. «Done» states `aftersales.service_order_position.done`
  (`people`: the clocks it ended) in its transaction; platform tells the colleagues (ADR-172). A done position
  is not changed or deleted (`service_order_position_done`). A stopped job's open labour counts for «work
  done» until KAN-870 (Anto: it stops). `work_guard` reads the clocks (checks 6–9 end to end). API
  `api/workshop.py` under `/technician/…`, matrix row `workshop_clock` (technician, the manager), money-free
  schemas `schemas/workshop.py` (check 25 walks them; «Any role» rows reach him until KAN-869).
  A job's first start that day moves the planner (2c), its last labour «done» ends its work there (2d;
  `planning-work-follow.md`); corrections (3): `aftersales-clock-corrections.md`. Still
  to come: the phone screens and «Arbeit & Zeit».
- **The responsible advisor (KAN-866)** is Sales' seller rule (`services/advisor.py`): the creator, the
  order's PATCH `advisorUserId` (open orders, 422 `service_order_advisor_not_acting`), D1's column and chip
  `unassigned`; the provider's group `orders` hands a leaver's open orders over. A decline, delete or stop
  that releases bookings tells the advisor (`…booking_release.decided`, ADR-172), never about their own change.
- **States and refusals** are the slice page's section 3 tables (order, job and answer, position,
  stay, clock, check, «Rechnungsbereit», booking); a refusal says why in one sentence. Its 49 checks
  (section 7) are the acceptance tests: a ticket cites its checks by number.
- **«Blocked» (check 2) is the contact's «Gesperrt»** (`ContactRef.blocked`; Anto, 2026-11-26, KAN-810
  Q1 option 1), refusing an order's contact or invoice recipient — never the credit block, which only
  makes payment «at pick-up» (3.7, check 38). Fixed-price labour is always typed (Q2, option 4).
- **Who may do what** (ruling 180): every decision at the desk is open to the role `aftersales`; the
  technician has what is on their phone (no prices anywhere, decision 7); the manager has everything.
  Every screen sits behind the `aftersales` module switch (off → 404 for everybody).
- **An order follows a merge** (KAN-837, `services/order_references.py`): `aftersales.contact_merged` and
  `aftersales.vehicle_merged` move every order naming the duplicate (any state; prices untouched, ruling 178),
  audited, with the survivor's name. Creating an order and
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
  `/administration/service-catalogue`. «From the catalogue» is `POST /service-orders/{id}/jobs/{jobId}/service-packages`
  (If-Match on the order): labour lands as labour by time with the package's time and unit, priced by
  `positions.propose_rate` (check 11), `check_needed` copied onto `service_order_position`; whole or not
  at all (`service_package_labour_rate_missing`); an inactive package 409 `service_package_inactive`; the order's version
  moves once per copy. D13's third choice «Aus dem Katalog» (`PositionDialog`) lists `?active=true` and calls it.
  Nothing on a workshop position names the package (check 45); the history row names it. Copied from a
  sister Betrieb by `ServiceCatalogueCopier` through `app.core.configuration_copy` (its own session,
  ADR-047, ADR-236), after platform's subsets: a category or O18/O19 arriving in the same copy counts
  (KAN-863, ADR-241). A copy never reactivates a package the target set inactive (`package_inactive_here`). Nexotec ships no package (ruling 174).
