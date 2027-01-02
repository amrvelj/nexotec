---
paths:
  - "app/worker.py"
  - "app/consumer_registry.py"
  - "app/outbox_drain.py"
  - "app/daily_job_registry.py"
  - "app/reconciliation_runner.py"
  - "app/core/outbox*.py"
  - "app/core/consumer.py"
  - "app/core/reconciliation*.py"
  - "app/core/daily_scheduler*.py"
  - "app/core/due_work*.py"
  - "app/core/observability.py"
  - "app/*/daily_jobs.py"
  - "app/*/consumers.py"
  - "app/**/*consumer*.py"
  - "app/**/*reconciliation*.py"
  - "app/*/services/*label*.py"
  - "app/platform/*/services/*label*.py"
  - "scripts/*outbox*.py"
  - "tests/cross_context/test_consumer_redelivery_idempotency.py"
  - "tests/**/test_*label*.py"
  - "tests/core/test_outbox.py"
  - "tests/core/test_daily_scheduler.py"
  - "tests/core/test_worker_observability.py"
  - "tests/cross_context/test_reconciliation*.py"
  - "app/core/merge_chain.py"
  - "tests/cross_context/test_kan1001_merge_chain_race.py"
  - "app/api/v1/outbox_drain.py"
  - "app/platform/identity/services/on_demand_delivery.py"
  - "app/core/heap_freeze.py"
  - "tests/core/test_kan1226_heap_freeze.py"
---
<!-- Maintainer note. Moved out of events.md by KAN-615 (2026-11-13) so the broad file stays
small; ADR-047 addendum, ADR-081, ADR-105, ADR-107. Last verified against main@e3ef324 (2026-12-21); planning's jobs added by KAN-808 PR-1b. -->

# The worker, daily jobs and label refreshes

- **Registration:** consumers in `app/consumer_registry.py` (KAN-1083, ADR-333: one function per consuming context, every `consumer_name` a literal; `app/worker.py::register_handlers` delegates; per event type the registration order is the run order) (event type +
  `consumer_name`), daily jobs in `app/daily_job_registry.py::register_daily_jobs` (KAN-865), run in registration order by
  `app/core/daily_scheduler.py`. A repair is registered after `reconciliation.run_all`;
  Vehicle's configuration purge is last (retention, not a repair). Sales deletes a draft offer 30 days after its last
  change (`sales.drafts.purge_untouched`, ADR-508; `app/sales/services/draft_retention.py`).
- **A daily job that raises is retried the same day**, 1 min doubling to 1 h: the first failure
  of an episode logs ERROR, retries WARNING, a still-failing episode re-alarms after 24 h, the
  first success logs "daily job recovered". The episode lives in process memory.
- **Work that falls due at a moment is a due row** (KAN-1592, ADR-427; `app/core/due_work.py`), never a daily job that
  scans: the owner writes it in its own transaction (`schedule_due`, a key unique per handler; the same key again moves
  it), takes it back with `withdraw_due`, and registers a handler (`register_due_handler`, with a time budget, Postgres's
  `statement_timeout`) in `app/due_handler_registry.py`, which the worker and the web app (the drain) both call (KAN-1921). The worker's loop runs `run_due_work` each cycle: each row locked `SKIP LOCKED`, its handler in a
  savepoint of that transaction, marked done before the commit; the handler re-checks its condition and makes an effect
  outside the database safe to repeat. A failure retries after 1 min, then 2 min; the third goes `dead` with an ERROR. A handler's failure is counted in its own transaction after the savepoint, the row still locked (no other worker runs it before its pause); a failure after the handler (the done-marking, the commit) counts as the handler's: both roll back, the attempt is counted in a new transaction while the row is still due by the cycle's clock.
  Gauges `dms.due_work.lag_seconds`, `dms.due_work.dead_count`. The worker's heartbeat (`worker_heartbeat`, every 30 s)
  is read by `worker_state` — `/platform/status` shows it (`GET /v1/platform/worker-status`, staff).
- The worker reports ERROR lines to Sentry and exports the heartbeat's gauges over OTLP, each
  inert while its `DMS_*` variable is unset, as its own service `<DMS_OTEL_SERVICE_NAME>-worker`
  beside the web's (ADR-105).
- **Each long-running process freezes its start-up heap once** (`app/core/heap_freeze.py::freeze_start_up_heap`, end of
  the web's lifespan and of the worker's `run`; ADR-387, KAN-1226); a test entering the worker's `run` patches it out.
- **No query string leaves the process** (KAN-829, revDSG): a search's `?q=` carries names, phones, e-mails, UIDs.
  `app/core/observability.py` scrubs it from uvicorn's access line (`QueryStringAccessLogFilter`, on the
  `uvicorn.access` logger whatever the start command), from every server span (`instrument_app`'s request hook)
  and from Sentry events (`before_send`: the query string and the `Referer`'s query — the same-origin SPA writes a
  list's search into its own URL); `tests/core/test_kan829_no_query_in_logs_or_traces.py` starts the server as
  production does.
- **Repairs today** (each the owner's daily job with its own record): Stock's orphan-reservation
  sweep `inventory.orphaned_reservations.release` (`inventory.md`); Stock's `inventory.merged_record_items.repair` (KAN-724: re-runs the merge consumer's move for an item left on a merged record, once nothing blocks it); Planning's `planning.merged_record_bookings.repair` (KAN-1036: moves a booking still naming a merged record, written after the merge consumer ran, onto the live record; composed in `app/planning_vehicle_merge.py`); Vehicle's `vehicle.group_vehicles.fill` (KAN-1339, `vehicle-list-scope.md`); `platform.user_expiry`'s
  retry of a hand-over a module refused (30 days; the Sales and Contacts StateChecks name the
  record meanwhile); `platform.connected_account.repair`, ending at the provider a revoked grant
  still holding a reference (the platform StateCheck names it first); `aftersales.booking_releases`
  (KAN-812), carrying out a release in the planner a workshop order decided that did not go through
  (its row `service_order_booking_release`; the aftersales StateCheck names one pending after a day);
  `aftersales.work_follows` and `aftersales.work_ends` (KAN-814 parts 2c, 2d), the planner's follow of a technician's start and end of a job's work (`service_order_work_follow`, `service_order_work_end`).
- **A label refresh is not a repair.** A three-column-pattern label is a copy, refreshed on
  purpose; its age is the gauge `dms.label.age_seconds` (threshold in README's alarm table).
  Jobs: `contact.vehicle_party_labels`, `contact.advisor_labels`, `sales.owner_labels`,
  `sales.contact_labels`, `inventory.configuration_labels`, `integration.location_labels`
  (KAN-222: a connection's and, KAN-226, a Business Profile binding's copy of its location's name), `integration.dealership_labels` (KAN-1239: a connection's copy of its Betrieb's legal name, which the platform connections grid sorts on), `inventory.location_labels` (KAN-739: a
  stock item's copy of its location's name), `inventory.supplier_labels` (KAN-465: its supplier contact's; KAN-1265 PR 9a-2: its order's too), `planning.person_labels` and
  `planning.location_labels` (KAN-808: a planner resource's user and location names) and
  `aftersales.order_labels` (KAN-837: a workshop order's contacts, car, location and (KAN-866) advisor, every order; KAN-845: its labour positions' category names — an open order's follow, a frozen order's are kept and restamped), `aftersales.package_labels` (KAN-818: a service-catalogue position's labour category; KAN-964 PR-6: an article's number and name — never the position's text; KAN-1389: the needs' planner list names on package, kind of work and job, a deleted entry's copy kept and restamped), `aftersales.due_date_labels` (KAN-1529: a due date's car name), `platform.labour_rate_agreement_labels` (KAN-831: an agreement's contact, read in the composition root `app/labour_rate_agreement_merge.py`), `parts.supplier_labels` (KAN-963: the supplier contact's name on `parts_supplier`), `parts.location_labels` (the location's name on `parts_location`), `worktime.person_labels` and `worktime.break_locations` (KAN-1872: the user's name on a person and, KAN-1873, on an absence; the location's on a fixed break) and `valuation.configuration_labels` (KAN-1033: a valuation's configuration label — a label, not a frozen record; the appraised car's own columns, ADR-066, and the provider quote's label are never touched). Shared rules: no `version` bump, a
  current label only restamped, a deactivated user's label kept, an id naming nothing left alone (except the needs' planner entries, KAN-1389/ADR-517: Planning hard-deletes them unseen, so the copy is restamped and Aftersales' reconciliation reports it, a sister Betrieb's id too), batches `FOR NO KEY UPDATE SKIP LOCKED` (the vehicle-party job locks in id order and
  waits — `contact-vehicle-party.md`).
- **A merge consumer moves records to the chain's end read under its lock** (KAN-1001, ADR-296):
  duplicate's lock first, then `app/core/merge_chain.py::locked_end_of_chain` (lock the end,
  read it again, repeat; locks only down the chain). Sales, Stock, Aftersales and Valuation's
  `contact.merged` consumers use it (`test_kan1001_merge_chain_race.py`); so does Parts', which
  locks the pair {duplicate, end} sorted and hands in `release` to give a moved end's pair back
  (`locked_end_of_chain(release=…)`, KAN-1035, ADR-317).
- **One consumer orders itself** (ADR-232): `platform.labour_rate_agreements_on_contact_merged` waits for earlier
  `contact.merged` into the same contacts by reading `outbox_message`/`processed_event` (a tie to the Postgres
  transport); replay its dead letters oldest first. Not a pattern to copy without an ADR.
- **A label may also follow its owner's event** (`vehicle.vehicle_mdm.summary_changed` →
  `contact.vehicle_party_labels_on_summary_changed`): the consumer re-reads the label through
  the owner's `public`, never trusting the payload (delivery is unordered); the nightly job stays
  the backstop.
- **Vehicle keeps a configuration a host took** from the hosts' facts (six consumers
  `vehicle.configuration_taken_by_*`, the workshop order's included, KAN-862); `vehicle.configurations.purge_unattached` asks the hosts'
  read-only `referenced_configuration_ids` before deleting one never taken, 30 days after
  creation (`vehicle-configurator.md`).
- **Staging's drain on demand** (KAN-952, ADR-263): `app/outbox_drain.py` runs the worker's consumers
  over what is due, once — `python -m app.worker --drain` or `POST /v1/platform/outbox/drain` (the «no
  worker» notice's button; 403 in production) by a platform admin or, since KAN-962 PR-6, the manager of
  the active test Betrieb (`is_test_dealership`; `platform.public.on_demand_delivery`, which the session's
  `mayDeliverEventsOnDemand` asks too). No daily job; then
  every marketplace feed recorded as due is sent, window or not (KAN-1032, `feed_window.send_due(flush=True)`). Then one due-work pass (KAN-1912, ADR-427): the due rows whose moment has come by the drain's moment, after the consumers; a failing pass is logged, never a failed drain.
