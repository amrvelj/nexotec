# dms-platform

Backend for the Automotive DMS Master Data Management (MDM) shell —
Dealership, User, Contact and Vehicle, built for the Swiss market (the
shell's Transaction went with the legacy table, KAN-555).

Spec of record: `PLANS/DMS_MDM_V1_SPEC.md` + `PLANS/DMS_MDM_V1_SWISS_ADDENDUM.md`
in the CTO workspace.

## Status

**Issue #1: platform foundation** — infrastructure every entity is built on:

- FastAPI app, versioned under `/v1`
- Tenant/access-role JWT auth boundary (`app/core/auth.py`)
- UUIDv7 primary keys, monotonic within a process (`app/core/uuid7.py`)
- Append-only audit log (`app/core/audit_model.py`, `app/core/audit.py`)
- Optimistic concurrency via `version` + `If-Match` (`app/core/concurrency.py`)
- POST idempotency-key handling (`app/core/idempotency.py`)
- Cursor pagination (`app/core/pagination.py`)
- Tenant-scoped lookups that 404 (never 403) across tenants (`app/core/tenancy.py`)
- Canonical error taxonomy: 400/401/403/404/409/422 (`app/core/errors.py`)
- Reusable model mixins for future entities (`app/core/base.py`)
- Alembic migrations targeting Postgres

**Issue #2: Dealership + User bootstrap** — the first business entities:

- `Dealership` (`app/platform/organisation/models/dealership.py`, renamed from `Dealer` in
  WP-3): the tenant root, Swiss address, canton validation, the public,
  checksum-validated, unique `uid` (KAN-197, D-A-22 — it replaced the
  encrypted `tax_id`). WP-3 adds
  `DealerGroup` and `Location` in the same module — the three-level
  organisation model (group → dealership → location, ADR-014); the
  dealership stays the tenant, `tenant_id` unchanged.
- `User` (`app/platform/identity/models/user.py`): tenant-scoped, first FK relationship
  in the schema (`user.tenant_id → dealership.id`), globally-unique email
- `POST /v1/dealerships` (platform-admin only), `POST /v1/dealerships/{id}/users`,
  full CRUD + audit-log endpoints — see `app/platform/organisation/api/dealerships.py`
- Legal identity (legal name, uid, VAT) and status (Dealership) and
  role/access_role/status (User) changes are audit-logged; `offboarded` and
  `terminated` are terminal states
- Postgres CI test lane (see "Running tests") — CTO's merge condition, since
  this is the first PR with a real FK to verify against Postgres, not just
  SQLite's more permissive constraint enforcement

## Local setup

Requires Python 3.13+ and Docker (for local Postgres).

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

cp .env.example .env   # adjust if needed
docker compose up -d db

alembic upgrade heads
uvicorn app.main:app --reload
```

The app reads config from environment variables prefixed `DMS_` (see
`app/core/config.py` and `.env.example`), loaded via `pydantic-settings`.
Google Places Autocomplete on the address forms (KAN-37, ADR-101) needs
`DMS_GOOGLE_PLACES_BROWSER_KEY`, Nexotec's own browser key: optional, off
everywhere while unset, pasted per environment (never committed) — the
Google Cloud setup, the key's restrictions and the staging check are the
runbook *Google Places go-live* (Notion › Nexotec › Runbooks, KAN-451).

Verify it's up:

```bash
curl http://localhost:8000/v1/healthz
# {"status":"ok"}
curl http://localhost:8000/v1/readyz
# {"status":"ready"} — or 503 {"status":"not_ready"} if the database isn't reachable (the reason goes to the log only)
```

## Running the whole stack (WP-2 PR-3)

One command brings up Postgres, the API, and the outbox worker together,
seeded, on a clean machine — no local Python/Node install required:

```bash
make up
```

First run generates a local-only `.env` with fresh dev secrets
(`DMS_TAX_ID_ENCRYPTION_KEY`, `DMS_JWT_PRIVATE_KEY`) if one doesn't already
exist — see the Makefile's own comment for why. `make down` stops it,
`make logs` tails all three services. This is `docker-compose.yml`'s `app`
and `worker` services — same image (`Dockerfile`), different entrypoint;
not a second deployable (ADR-001/ADR-015), the same web/worker split
`render.yaml` documents. On Render's staging the worker is *not*
provisioned (no free worker plan — KAN-234; `app/worker.py::register_handlers`
and `app/daily_job_registry.py::register_daily_jobs` list what that disables), so event-driven and
nightly flows run in CI and in docker-compose but are not rehearsed on
staging. ADR-081 (option D,
2026-10-10) keeps staging as it is and documents the gap instead of closing
it: the staging UI says so on every signed-in screen (KAN-275, ADR-084 —
`VITE_OUTBOX_WORKER_ABSENT` in `render.yaml`'s build command), and each
affected module PRD carries the same status line.

## Staging sign-in (KAN-551)

Staging has **no shared login**. With the identAPI sandbox connection
configured there (ADR-113), whoever signs in reaches licensed auto-i-dat
data, and the test agreement (§3, §8) excludes third parties and
prospective customers. So every account on staging is a named person, and
the demo Betrieb (`Demo Garage AG`) enforces a second factor for everyone.
Locally (`make up`, the desktop preview, cloud sessions) the password demo
account stays — `DMS_SEED_DEMO_PASSWORD`, `scripts/seed_staging_demo.py`'s
local path.

- **The first manager** is invited by the deploy: set
  `DMS_STAGING_FIRST_MANAGER_EMAIL` (optionally `…_FIRST_NAME` / `…_LAST_NAME`)
  in the Render service's Environment tab; the next deploy mails the
  invitation. Accept it, set a password, enrol an authenticator app or a
  passkey on the screen that follows. Later deploys leave that account
  alone. If the invitation expired (14 days) or never arrived, use
  «Passwort vergessen» on the sign-in screen with the same address — never
  a second deploy. A delivery failure is a `mail_delivery_failed` auth event
  (`GET /v1/dealerships/{id}/auth-events`) and an ERROR line in the Render
  log.
- **The first Nexotec staff user** (KAN-1056) is invited the same way:
  set `DMS_STAGING_PLATFORM_ADMIN_EMAIL` (optionally `…_FIRST_NAME` /
  `…_LAST_NAME`) to an address no other user holds — a Gmail «+» alias of
  your own reaches the same inbox. The account is `platform_admin`, homed in
  the platform tenant, and enrols a second factor at its first sign-in. It
  sees «Ereignisse zustellen» (KAN-952), as only the test Betrieb's
  Geschäftsführer does besides (KAN-962 PR-6, below). An invalid
  address skips only this step: the deploy log prints the refusal and the
  seed exits 1 after the first manager and MFA steps have run (KAN-1061).
- **A demo viewer** (a colleague, a reviewer — never a prospective customer
  or another third party while the identAPI test access is connected) is
  invited by a manager from Verwaltung › Betrieb › Benutzer › «Benutzer
  einladen», with the roles they need and no manager flag. They set their
  own password from the mail and must enrol a second factor before any
  screen opens. **Remove them** with the row menu's «Deaktivieren» on the
  same screen when the demo is over (their records go to the queue you
  choose; the audit log keeps who did it). There is no delete.
- **The shared demo login of earlier deploys** (`demo@nexotec-staging.example`)
  is deactivated by `scripts/retire_staging_shared_demo_user.py`, which the
  start command runs with `--commit` on every deploy: it waits until a
  personal dealer manager has signed in with (or enrolled) a second factor, then
  deactivates the shared user (reason `kan551_shared_demo_login_retired`
  in the audit log) and hands its records to the unassigned queues. Delete
  `DMS_SEED_DEMO_PASSWORD` from the Render service afterwards; it is not
  read any more.

### The test Betrieb (KAN-962, ADR-310)

Claude Code signs in to staging without Anto through a Betrieb of its own,
**«Claude Testgarage AG»**, in its own group: nothing it creates appears in
«Demo Garage AG», and its users cannot read the demo Betrieb's records
(`tests/test_seed_test_betrieb.py`). Its three users sign in with a password
and **no second factor** — this Betrieb only (Anto, 2026-12-03):

| User | Address | Role |
|---|---|---|
| Geschäftsführer | `claude-geschaeftsfuehrer@testgarage.nexotec-staging.example` | Betriebs-Admin, sales, aftersales (the service advisor), inventory |
| Seller | `claude-verkauf@testgarage.nexotec-staging.example` | sales, inventory |
| Technician | `claude-werkstatt@testgarage.nexotec-staging.example` | technician (the phone screens) |

- **Set up once (Anto):** choose three passwords (12 characters or more,
  none naming the Betrieb or the user) and paste them as
  `DMS_TEST_BETRIEB_MANAGER_PASSWORD`, `…_SELLER_PASSWORD` and
  `…_TECHNICIAN_PASSWORD` into the Render service's Environment tab **and**
  as secrets of the Claude Code environment. Never in the repository.
- **Every deploy** runs `scripts/seed_test_betrieb.py`: it creates the
  Betrieb and the users once, licenses every module, keeps MFA enforcement
  off (switching it back, audited, if someone turned it on) and sets each
  password from its variable, so a rotated secret takes effect on the next
  deploy. All three variables or none: a missing one, or one the password
  policy refuses, writes nothing and the deploy goes on. A password the change
  itself refuses later (one reused) stops the seed there and names its
  variable; what it wrote before stays. It refuses every environment but staging
  and the local ones. Then, on every deploy as well:
  - it accepts each current version of the terms of use and the DPA for the
    Betrieb as a system entry, naming nobody (KAN-962 D4, Anto, 2026-12-10);
  - it creates seven more staff (five technicians, parts, accounting) once, left
    invited, never mailed and without a password: they cannot sign in;
  - it sets the Betrieb up (`scripts/seed_test_betrieb_setup.py`) as its
    Geschäftsführer would in Dealer
    Administration, through the application's own API in its process, signed
    in as him (each deploy so writes his sign-in and sign-out and his last
    sign-in time): what the setup checklist misses, three labour categories
    with rates, two service packages, six people in the planner with working
    hours, five workplaces. It completes a list while every entry is its own
    and leaves a list the Betrieb changed as it is; an entry switched off counts
    as there. One of its own entries removed from a list that holds only its own
    comes back, since a removed entry cannot be told from one not yet written.
    A request the application refuses stops the seed there, naming the step;
    the deploy goes on.
  - Nexotec's starting sets (article groups, units, technician and workplace
    types) arrive with the next delivery of events, as for every Betrieb; the
    seed delivers none, because a delivery delivers every Betrieb's events.
    The checklist asks for an article group before that, so while the Betrieb
    has none its Geschäftsführer adds one of its own («Fahrzeugpflege»).
  - Once the checklist is complete it activates the Betrieb through
    «Betrieb aktivieren» as its Geschäftsführer (KAN-962 PR-7): the number
    ranges freeze and he is recorded as the one who activated it. A Betrieb
    already trading is left as it is (the one on staging before PR-7 trades
    without an activation date).
  - It marks the Betrieb as Nexotec's own test one (`is_test_dealership`,
    KAN-962 PR-6, Anto's D2 = A), audited when a run sets it; nothing else
    sets the mark. Its Geschäftsführer then sees «Ereignisse zustellen» in
    the «no worker» notice and delivers the pending events on demand, as a
    platform admin does (every Betrieb's, never in production); the seller
    and the technician do not.
  - In the same session it adds the sample records (KAN-962 PR-4): four
    contacts (Laura Muster; Marc Exemple, who writes in French; the fleet
    customer Beispiel Logistik AG; the importer Muster Import AG, a supplier),
    each at an address under `.example` and without a telephone number; three
    customer cars, each with a plate and an owner; Marc Exemple's car valued by
    hand for a part-exchange; four stock cars with prices (one ordered and not
    yet bought, a demonstration car and a used car bought from the importer, a
    new car bought and reserved for Beispiel Logistik AG by a confirmed
    contract); and Laura Muster's open offer for the used car, owned by the
    seller; the offer and the contract name their car, as one made on screen
    does. The cars are matched to passenger cars of the catalogue's global
    variant master data (Anto, 2026-12-14), read through `vehicle.public` as
    ids: each car one that fits its part (built in the month a customer car or
    the used car was first registered; the demonstration car built then and
    still built; a new car still built, the bought one built by the day it was
    bought), of another make for each while there are makes, then of another
    model. A stock car's prices are shares of its catalogue car's new price with
    VAT (the Betrieb's rate added where the catalogue states it without), and so
    is the trade-in offer. Where the catalogue holds none (a local
    database) the stock cars and the valuation are named by hand at fixed
    prices, and the customer cars carry no make and model. The seed prints none
    of the catalogue's names. Each record is known
    by its e-mail address, VIN (invented, `NXTKAN962…`) or customer and car,
    and is written once: what the Betrieb has since done with it stands (an
    ended plate or owner too), and a step the seed left half done is finished.
    No car is sold: the invoice that takes it out of stock comes with a
    delivery of events. The records are in `scripts/seed_test_betrieb_samples.py`.
- **Signing in from a session:** `scripts/dev/staging-session manager`
  (or `seller`, `technician`) writes a Playwright storage state into the git
  directory; `browser.new_context(storage_state=…)` opens staging signed in.
  It refuses every base URL but staging's and a loopback address. A session
  ends at midnight Europe/Zurich: run it again the next day.
- **The unattended run** (KAN-962 PR-8): `python scripts/staging_test_betrieb_run.py`
  signs in as all three users, takes Laura Muster's open offer to «Rechnung
  anfordern» (the Geschäftsführer delivers the pending events on the way) and
  her car through a workshop order to «Rechnungsbereit», asks for the reset and
  starts one staging deploy through Render's deploy hook, then waits until the
  new Betrieb trades with its samples. Staging answers nothing while Render
  swaps its instance, and the run waits through that; it gives up when 30
  minutes after the deploy's start the reset is still not there. The hook is
  `DMS_STAGING_DEPLOY_HOOK_URL`, a secret of the Claude Code environment (Anto,
  2026-12-15; Render, dms-staging, Settings, Deploy Hook): only dms-staging's is
  called, and it is never printed. Without it the next deploy carries the reset
  out, and a Betrieb an earlier run used stops the next run until then; with it
  such a Betrieb is reset first. Everything goes through the API, as the users'
  screens call it; no browser. Exit 0 when every step passed, 1 when one stopped
  (the line names the step and the server's reason), 2 for a refused setting.
- **No auto-i-dat connection:** connections are per Betrieb (ADR-013) and
  the test Betrieb holds none, so nothing it does calls the identAPI. It
  still reads the global variant master data every Betrieb reads
  (`vehicle-catalogue.md`). Connecting it waits on auto-i-dat's answer about
  automated use of the test access.
- **Reset** (KAN-962 PR-7, Anto's D1 = A): the Geschäftsführer asks for it
  with `POST /v1/platform/test-dealership/reset` (202; never in production;
  his colleagues and every other Betrieb's manager get 403), as a session
  with no person present does at the end of its run. Until the next deploy
  everything works as before. The seed's next run then archives the Betrieb
  (offboarded; its users deactivated and their addresses released with
  `+archiviert-<date>-…`; its name and its group's with «(archiviert, Datum)»;
  its UID released; nothing deleted) and makes a new one from nothing, in a
  new group, with the same three sign-ins. Staff lists hide the archived
  ones; read by id they are there. The sample cars keep their VINs (vehicles
  are global records).

## The demo provider's code map (KAN-649)

The demo catalogue provider (`auto_i_dat_mock`) answers with auto-i's own
codes, but the seeded code map names the real provider (`auto_i_dat`) only,
so without a copy every coded field the demo returns is a mapping gap and
the demo screens show «—». `scripts/seed_demo_provider_code_map.py` copies
the real provider's mappings to the demo provider (idempotent) and then
resolves every open demo gap it has just mapped through the production
resolve path (`catalogue_admin.resolve_gap`, a system resolve with its
reason audited), filling the fields the gap left empty; a gap whose code
is still unmapped stays open.

```bash
python scripts/seed_demo_provider_code_map.py
```

Run it once per local or staging database, and **again after every deploy
whose migration seeds new `auto_i_dat` mappings** — nothing runs it for you.
Not a migration on purpose: the mock is demo data, and production never
carries a mock connection (KAN-489).

## Observability (WP-2 PR-3, closes G-16)

Structured JSON logs with `correlationId`/`tenantId` on every line always
apply — no external service required. `X-Correlation-Id` is accepted on
the way in and echoed back on the way out; a request without one, or with
one that is not a UUID, gets a generated one. Every event the request
publishes carries that id as its `correlationId`; an event a consumer
publishes carries its parent's, with the parent's `eventId` as its
`causationId`; each daily job run and each pass of the web's data export
runner has its own, its failure line included (KAN-125, KAN-757,
`app/core/correlation.py`); a dead-lettered message is logged under its own. `GET /v1/readyz` checks the database is actually reachable
(`GET /v1/healthz` deliberately stays a static liveness reply — see its own
docstring for why touching the database there would be the wrong design).

Tracing, metrics and Sentry error reporting are entirely optional and
genuinely inert until configured — see `.env.example`'s commented-out
`DMS_OTEL_*`/`DMS_SENTRY_DSN` vars. Point `DMS_OTEL_EXPORTER_OTLP_ENDPOINT`
at Grafana Cloud's OTLP gateway to get distributed traces (via
`opentelemetry-instrumentation-fastapi`, auto-instrumented) and RED metrics
per endpoint for free. The two processes report as two services (KAN-304):
the web process as `DMS_OTEL_SERVICE_NAME` (default `dms-platform`), the
worker as the same name with `-worker` (`dms-platform-worker`), so its traces
and the gauges below sit under their own entry in Grafana's service list and
an alert scoped to one process needs no attribute filter. `app.worker`'s
heartbeat (`app/worker.py::_heartbeat`)
additionally emits nine gauges every 30s once metrics are configured (eight
with a suggested alert; consumer lag is a dashboard signal, KAN-286):

| Metric | What it means | Suggested alert |
| --- | --- | --- |
| `dms.outbox.lag_seconds` | Age of the oldest still-pending outbox message | fires if > 300s |
| `dms.outbox.dead_letter_count` | Messages that exhausted all retry attempts | fires if > 0 |
| `dms.due_work.lag_seconds` | How late the oldest pending due row is (`app/core/due_work.py`, KAN-1592, ADR-427: work that falls due at a moment); 0 when nothing is overdue | fires if > 900s |
| `dms.due_work.dead_count` | Due rows whose last attempt failed (the dead-letter list; each also logged as an ERROR) | fires if > 0 |
| `dms.consumer.lag_seconds{consumer_name=...}` | Time since a consumer last processed anything | dashboard only, no alert — see the outbox rows (KAN-286) |
| `dms.label.age_seconds{label=...}` | Age of the stalest denormalised cross-context label, per label (KAN-84: `vehicle_party.vehicle`, refreshed by the nightly `contact.vehicle_party_labels` job; KAN-403: `contact.advisor`, refreshed by `contact.advisor_labels` — an advisor id that names no user is never restamped and keeps this one firing: look for it in `contact.advisor_id` before suspecting the job; a contact a writer held when the job passed keeps it firing until the next night; KAN-404: `sales.owner`, the responsible seller on offers, contracts and deal rows, refreshed by `sales.owner_labels` — the same reading: look for an `owner_user_id` that names no user first; KAN-590: `sales.contact`, the contact's label on offers, contracts and deal rows, refreshed by `sales.contact_labels` (open work is relabelled, signed work keeps its name and is only restamped) — look for a `contact_id` naming no contact, or a merged one whose rows `sales.contact_merged` has not moved (a dead letter), first; a row a writer held when the job passed keeps it firing until the next night; KAN-534: `inventory.configuration`, a stock item's configuration label, refreshed by `inventory.configuration_labels` — look for a `stock_item.configuration_id` naming no configuration, or another Betrieb's, first; KAN-222: `integration.location`, a connection's copy of the name of the location it is bound to, refreshed by `integration.location_labels` — look for an `integration_connection.location_id` naming no location, or another Betrieb's, first; KAN-1239: `integration.dealership`, a connection's copy of its Betrieb's legal name, refreshed by `integration.dealership_labels` — look for an `integration_connection.tenant_id` naming no Betrieb first; KAN-739: `inventory.location`, a stock item's copy of its location's name, refreshed by `inventory.location_labels` — look for a `stock_item.location_id` naming no location, or another Betrieb's, first; KAN-465: `inventory.supplier`, a booked stock item's copy of its supplier contact's name, refreshed by `inventory.supplier_labels` — look for a `stock_item.supplier_contact_id` naming no contact, or a merged one `inventory.contact_merged` has not moved (a dead letter), first; KAN-808: `planning.person`, a person resource's copy of its user's name, refreshed by `planning.person_labels` (a deactivated user keeps the name and is only restamped) — look for a `planning_resource.user_id` naming no user first; `planning.location`, a planner resource's copy of its location's name, refreshed by `planning.location_labels` — look for a `planning_resource.location_id` naming no location, or another Betrieb's, first; a resource a writer held when the job passed keeps either firing until the next night; KAN-831: `platform.labour_rate_agreement`, an agreement's copy of its contact's name, refreshed by `platform.labour_rate_agreement_labels` (a row a merge set aside is not counted) — look for a `labour_rate_agreement.contact_id` naming no contact, or a merged one `platform.labour_rate_agreements_on_contact_merged` has not moved (a dead letter), first; KAN-837: `aftersales.order`, the stalest of a workshop order's five labels (its three contacts, its car, its location), refreshed by `aftersales.order_labels` — look for an id naming nothing, a merged contact or car `aftersales.contact_merged` / `aftersales.vehicle_merged` has not moved, or another Betrieb's location, first; KAN-818: `aftersales.package`, a service-catalogue position's copy of its labour category's name, refreshed by `aftersales.package_labels` — look for a `service_package_position.labour_category_id` naming no category of the package's Betrieb first (KAN-1389: a need's copy of a planner list entry is refreshed here too; an entry the Betrieb deleted keeps its last name, is restamped and is reported by reconciliation, so it never holds this one up); KAN-1529: `aftersales.due_date`, a due date's copy of its car's name, refreshed by `aftersales.due_date_labels` — look for a `service_due_date.vehicle_id` naming no record, or a merged one `aftersales.vehicle_merged` has not moved, first; KAN-963: `parts.supplier`, the copy of a supplier contact's name on what Parts keeps about it, refreshed by `parts.supplier_labels` — look for a `parts_supplier.contact_id` naming no contact, or a merged one `parts.contact_merged` has not moved (a dead letter), first; `parts.location`, the copy of a location's name on `parts_location`, refreshed by `parts.location_labels` — look for a `parts_location.location_id` naming no location, or another Betrieb's, first; KAN-1033: `valuation.configuration`, a valuation's copy of its configuration's label, refreshed by `valuation.configuration_labels` — look for a `valuation.configuration_id` naming no configuration, or another Betrieb's, first; a valuation a writer held when the job passed keeps it firing until the next night; KAN-1872: `worktime.person`, the copy of a user's name on a person whose working time is kept and (KAN-1873) on an absence, the staler of the two, refreshed by `worktime.person_labels` (a deactivated user keeps the name and is only restamped) — look for a `worktime_person.user_id` or a `worktime_absence.user_id` naming no user first; `worktime.break_location`, a fixed break's copy of its location's name, refreshed by `worktime.break_locations` — look for a `worktime_break.location_id` naming no location, or another Betrieb's, first) | fires if > 93600s (26h), per label |
| `dms.encryption.drift_count` | Sampled encrypted values (`contact.tax_id`, `integration_call_payload.payload`, `mfa_totp.secret`, `push_subscription.p256dh`/`.auth`) that the configured key no longer opens, plus contacts whose `tax_id_search_key` does not match their decrypted UID, in the latest nightly drift runs (KAN-828 PR-1, `app/core/encrypted_drift.py`; the rows are in `reconciliation_orphan` under the context `<context>.encryption`). While a key rotation runs (`DMS_TAX_ID_ENCRYPTION_KEY_PREVIOUS` set, ADR-365) a value or search key under the previous key is no finding; `scripts/rotate_encryption_key.py` and the runbook *Encryption key rotation* (Notion › Nexotec › Runbooks) move them. Unset until it has run once | fires if > 0 |
| `dms.encryption.previous_key_set` | 1 while `DMS_TAX_ID_ENCRYPTION_KEY_PREVIOUS` is set, 0 otherwise (KAN-1163, ADR-365). While it is set `EncryptedString` reads under the replaced key and the drift check accepts values under it, so a rotation done after a leak protects nothing until the runbook's last step unsets it. A rotation needs it for hours: run `scripts/rotate_encryption_key.py` until it reports nothing left, then unset it and deploy. Always set, 0 included | fires if 1 for 7 days (pending period 7d) |
| `dms.reconciliation.age_seconds` | Seconds since the nightly reconciliation (`reconciliation.run_all`) last completed a run; unset until it has run once | fires if > 93600s (26h), or if absent once the worker has run a day |

Consumers are registered in `app/consumer_registry.py` (KAN-1083, ADR-333), which
`app/worker.py::register_handlers` calls — the current list, one function per
consuming context, one `transport.register(...)` per consumer.
On every heartbeat the worker reports `dms.consumer.lag_seconds` for each
registered consumer that has processed at least one event (one that never
has leaves its gauge unset rather than reporting a sentinel). It is a
staleness proxy, not a queue depth: a consumer of a rare event
(`sales.contract.cancelled`, say) at a quiet dealership legitimately
processes nothing for days, so a fixed threshold on it would fire almost
permanently. A stuck consumer is caught instead by the two outbox rows, which
do not depend on how often an event occurs: its messages stay pending
(`dms.outbox.lag_seconds`) or end in the dead-letter queue
(`dms.outbox.dead_letter_count`) — Anto's decision, 2026-10-11 (KAN-286).
Configure the
actual Grafana alert rules in your Grafana Cloud instance against these
metric names — that's account-specific and isn't something a config file
in this repo can provision for you.

## Running tests

**Postgres is the only lane that gates a merge** (ADR-011,
`.github/workflows/test.yml`'s `postgres-part` jobs) — the real container from
`docker-compose.yml`. SQLite's weaker constraint/concurrency enforcement
can hide bugs (unchecked lengths, row locks, isolation differences) that
only show up against Postgres.

```bash
scripts/dev/bootstrap   # once per checkout: starts the database, creates dms_test_<checkout>
DMS_TEST_DATABASE_URL=postgresql+psycopg://dms:dms@localhost:5432/dms_test_root pytest
```

`dms_test_root` is the main checkout's test database; a worktree's is
`dms_test_<worktree name>` (bootstrap prints it). A Claude Code session
already exports `DMS_TEST_DATABASE_URL` for its checkout, so plain `pytest`
runs this lane there. **Never point `DMS_TEST_DATABASE_URL` at
`dms_platform`** (or a worktree's `dms_dev_*`): those are the dev databases
`make up` and the desktop preview run on, and `tests/conftest.py` drops and
recreates every table in the database it is given — your dev data, the
preview's log-in users included, would be gone.

`pytest -n auto` runs the same tests in parallel, one worker per core. Each
worker gets a database of its own beside the one named above (`dms_test_root_gw0`,
`_gw1` …), which `tests/conftest.py` creates and drops again (KAN-627);
`scripts/dev/check` and the nightly run do it this way, the night in eight parts on
eight machines (KAN-1661, ADR-537), cut by the measured times in `.github/suite-times.json`.
To measure them again: `pytest -n auto -p tests.suite_parts_plugin --part 1/1`, then
`python scripts/suite_parts.py times suite-part.json .github/suite-times.json`.

**SQLite is a fast, optional convenience** (ADR-011): it never gates a merge
and never counts as verification. Since KAN-661 the nightly workflow's
`sqlite-fast-lane` job runs it once a week (Sunday's night, KAN-908) only to keep it green; locally it is
`scripts/dev/check --fast`, or a `pre-commit` hook you can opt into:

```bash
pip install pre-commit
pre-commit install
```

That's `pytest` with no `DMS_TEST_DATABASE_URL` set (outside a Claude Code
session, which sets it) — same test suite
either way (`tests/conftest.py` picks the backend from that env var), just
faster and with no Docker required. Add the Postgres lane locally too
before pushing anything with a new FK/constraint — pre-commit running
green is not the same guarantee CI's Postgres jobs give you.

What the SQLite lane does **not** check: VARCHAR lengths (SQLite stores any
length), row locks (`with_for_update` is a no-op, so lock races and number
allocation under concurrency go untested), and the Postgres-only tests,
which skip. Foreign keys *are* enforced: `tests/conftest.py` turns
`PRAGMA foreign_keys` on for every connection. Every run's header names the
database it uses (unless `-q` hides the header, as `scripts/dev/check`'s
own step titles name the lane instead), and the short summary prints each
skip reason, so a fast-lane run never reads like the lane of record.

### The secret scan's pinned image (KAN-1124)

`pr-light`'s secret scan runs TruffleHog's image pinned by digest
(`.github/workflows/pr.yml`), never by a tag such as `latest`, so the scanner
changes only with a commit of ours; `tests/test_pr_light_token.py` refuses an
image run by tag. Dependabot cannot see an image inside a `run:` line, so the
pin is moved by hand, in a PR of its own, when a TruffleHog release is wanted
(a new detector, a fix):

```bash
TOKEN=$(curl -s "https://ghcr.io/token?scope=repository:trufflesecurity/trufflehog:pull" | python3 -c "import sys, json; print(json.load(sys.stdin)['token'])")
curl -sI -H "Authorization: Bearer $TOKEN" \
  -H "Accept: application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json" \
  https://ghcr.io/v2/trufflesecurity/trufflehog/manifests/<version> | grep -i docker-content-digest
```

Put the digest in `pr.yml` with the version in the comment above it; the PR's
own `pr-light` run is the scan's test on the new image.

## Database migrations

One chain per bounded context (PR-3, ADR-015), branched forward from a
frozen shared trunk — `alembic heads` lists all of them. Always use
`heads` (plural), never `head`: with multiple independent chains, the
singular form either fails or silently applies only one.

Every service that starts from this codebase migrates first — the web
service in `render.yaml`, both `app` and `worker` in `docker-compose.yml`,
and the Dockerfile's default `CMD` — so several `alembic upgrade heads` can
run against one database at the same moment. That is safe:
`alembic/env.py` holds a session-level Postgres advisory lock on its
connection for the whole run (polled with `pg_try_advisory_lock`), so a
second run waits until the first has finished and then finds nothing left to
apply — also across a migration that commits mid-run, as `CREATE INDEX
CONCURRENTLY` does (KAN-179). CI proves it with
`scripts/check_concurrent_alembic_upgrade.py` (KAN-92);
`tests/test_migration_lock_spans_autocommit_blocks.py` proves the
autocommit case.

```bash
alembic upgrade heads                                              # apply every context's head
alembic heads                                                      # list current heads, one per context
alembic revision --head customer@head -m "add loyalty tier"        # new migration, targets one context's chain
alembic upgrade base:e9dd878c7836 --sql                            # offline SQL preview — only up to here, see below
```

**Offline rendering (`--sql`) does not work across `b7c1e4a92f10`** (KAN-174):
`alembic upgrade heads --sql` exits 1 with a `TypeError` partway, because
that trunk revision reads rows through `op.get_bind()`, which has no
connection in offline mode. The same holds for every data migration after
it — each context's chain has at least one (`a7c4e91f6b2d` in platform,
`65aa495aaa91` in core, …), so no chain renders end to end either. New
migrations guard their data steps with `context.is_offline_mode()`
(`.claude/rules/migrations.md`); the ones on `main` are immutable. What
does render is a range of DDL-only revisions, `alembic upgrade <from>:<to>
--sql` — `base:e9dd878c7836` (everything before `b7c1e4a92f10`) and
`b7c1e4a92f10:f3a8c1d5e9b2` both exit 0, for example, and the platform chain
from KAN-204 up — `7d763a542516:<platform head>` — is held to it by
`tests/platform/test_platform_chain_renders_offline.py`. To see the whole
schema applied, run `alembic upgrade heads` against a throwaway database
(`DMS_DATABASE_URL` pointed at one), as `scripts/dev/check`'s migration
lane does; the migration tests get theirs from `tests/migration_support.py`,
which runs the same upgrade in process once per pytest worker (KAN-1017).

`--head <context>@head` matters for new revisions: without it, Alembic
doesn't know which chain (i.e. which `alembic/versions/<context>/`
directory) a new migration belongs to. A migration in one context's chain
must never touch another context's tables — that's the whole point of the
split; cross-context schema changes predate the split and stay in the
frozen trunk, they don't get new ones.

Downgrading needs the same care: `alembic downgrade -1` is undefined once
there's more than one head (one step back from *which* head?). Target an
explicit revision instead, e.g. `alembic downgrade <revision-id>`, or
scope to one context's own chain.

### One-time backfills after a deploy

Each is dry-run unless `--commit`, idempotent, and run once per environment after the deploy that
ships it (moved here from the rule files by KAN-615; the script's docstring is the detail):

- `scripts/backfill_vehicle_changed_flags.py` — flags deals frozen before a stock car changed (ADR-115).
- `scripts/backfill_open_deal_margins.py` — cost basis and margin of open offers and pending contracts
  by the one formula (KAN-1327), and of signed contracts that have none (KAN-1067); a confirmed
  contract keeps the figure it has (fixed at its signature by migration `7d3b9e1f4a60`). Run it right after
  the switch-over, before the new outbox worker starts. Render stops the old instance of a service with a disk before
  the new one migrates, so nothing is confirmed in between; only where an old instance served on after the migration add
  `--signed-before <when it stopped>`, or a contract it confirmed does not keep its figure. Staging runs it at every start, without the option.
- `scripts/backfill_pending_contract_reservations.py` — every pending contract with a stock car and no
  reservation asks for it, the oldest first (KAN-1588). Run it right after the switch-over, once the new
  outbox worker runs. Counts only; what Stock refuses needs its seller. Staging runs it at every start.
- `scripts/backfill_inventory_sales_contract_projection.py` — fills Stock's contract projection
  (ADR-145); run it once the old worker has stopped.
- `scripts/backfill_sales_stock_item_labels.py` — the stock number on deals written before it.
- `scripts/backfill_sales_deal_projection.py` — re-projects deal rows (live entity, stock number).
- `scripts/backfill_manual_configuration_reservations.py` — reserves a signed manual
  configuration's pipeline item and records cancellations (re-runnable).
- `scripts/backfill_contact_stock_item_booking.py` — re-seeds the contact context's stock-item
  bookings from the outbox.
- `scripts/backfill_valuation_contract_carry.py` — the valuation's carry rows for older contracts.
- `scripts/backfill_valuation_contact_from_signed_contract.py` — a used valuation naming no contact takes
  the buyer of the signed contract carrying it (KAN-928); two different buyers are left for a person.
- `scripts/backfill_vehicle_stock_holding.py` — Vehicle's projection of the records each Betrieb holds
  in stock (KAN-667, ADR-160); run it once the old worker has stopped.
- `scripts/backfill_vehicle_record_from_stock_purchase.py` — the record of a car bought before KAN-949
  takes its stock item's configuration link, catalogue variant, first registration and mileage, as the
  consumer `vehicle.record_on_stock_purchase` gives a car bought since (KAN-1089; re-runnable). `--commit`
  refuses while a `vin_assigned` fact is not yet applied: drain the outbox and replay its dead letters first.
- `scripts/backfill_trade_in_seller_on_stock_items.py` — the trade-in seller on stock items created
  before KAN-632, so their events carry it (KAN-674). Run it before the first production worker: the
  worker's Sales fallback is retired, so an event without the seller dead-letters.
- `scripts/backfill_group_vehicle.py` — the cars each dealer group's list «Fahrzeuge» shows (KAN-1339).
  Nobody has to run it: the worker's daily job `vehicle.group_vehicles.fill` does the same on its first
  poll after the deploy, and staging runs it at every start.
- `scripts/migrate_logo_urls_to_branding_assets.py` — every Betrieb's former `logo_url` into the
  object store as its primary branding asset (KAN-205); on production once the real object store exists.
- `scripts/backfill_stock_item_location_labels.py` — the location's name beside a stock item's
  location id, on items written before KAN-739 (the nightly `inventory.location_labels` run once).
- `scripts/repair_mapped_mapping_gaps.py --provider auto_i_dat` — closes every open mapping gap whose key a
  seed has mapped since through `catalogue_admin.resolve_gap`, filling the variants and provider configurations
  it left NULL (KAN-930/KAN-1309: fuel codes 5–8, 11, 14 and gearbox code 2, `20e812c01588`); on a database with
  the demo provider, `scripts/seed_demo_provider_code_map.py` after it.
- `scripts/continue_contract_and_stock_number_ranges.py` — each Betrieb's contract and stock number ranges
  take over the sequence their modules numbered with before (KAN-1335), so the Number ranges screen shows
  the true last number before the next record does. Run it with `--commit` after the deploy and before the
  new worker starts: until then the nightly reconciliation reports every existing contract and stock item of
  a Betrieb that has numbered nothing since. Staging runs it at every start.
- `scripts/restate_module_entitlements.py --module aftersales` — restates
  `platform.module_entitlement.granted` for every Betrieb that holds Aftersales, so a consumer that
  arrived after a Betrieb got the module still acts on it: the planner's starting sets (KAN-808,
  ADR-222), Parts' five units (KAN-963, ruling 196) and its seven article groups with their
  default (KAN-963, rulings 213 and 219). Run it once after the deploy that brings such a
  consumer or set — for Parts' units and groups every Betrieb given Aftersales before that deploy
  has none until then. A repeat copies nothing; a set already copied stays as the Betrieb left it.
- `scripts/restate_worktime_facts.py` — has worktime state its working patterns, breaks and absences
  again (KAN-1874, ADR-522), so the planner's copies hold what was entered before planning listened. Run it
  once with `--commit` after the deploy that brings KAN-1874, once the new worker runs; until then the planner
  does not know those breaks and absences. A repeat changes nothing, and it repairs a damaged copy.

## Conventions for entities built on this foundation (issues #2+)

- JSON request/response bodies: camelCase. DB columns: snake_case. FastAPI/
  Pydantic aliasing handles the translation at the API boundary.
- Every entity model inherits `PrimaryKeyMixin` (+ `TenantScopedMixin` unless
  it's explicitly tenant-agnostic like Vehicle, `VersionedMixin`,
  `TimestampMixin`) from `app/core/base.py`.
- Every tenant-scoped lookup goes through `app.core.tenancy.get_or_404` —
  cross-tenant access must return 404, never 403.
- Every mutating endpoint that used to read a module's own `_WRITE_ROLES`
  tuple now gates on `app.core.permissions.require_write("<capability>")`
  (or `require_read` for a tightened-from-"any role" read) — see that
  module's `CAPABILITY_MATRIX` for what's defined. `app.core.auth.
  require_access_role(...)` is still the right tool for a plain role-
  membership gate that isn't in the Notion permission matrix (the
  platform_admin-only endpoints).
- Every state-changing write to PII, title/custody, license/tax, or
  transaction-status fields calls `app.core.audit.record_audit_event`.
- List endpoints take `params: PageParams = Depends(page_params)` from
  `app.core.pagination`.
- PATCH/status-transition endpoints take `if_match: int = Depends(require_if_match)`
  from `app.core.concurrency` and call `check_version` before mutating.

## Out of scope

AUTO-i-DAT, Google Maps, Finance read-API, marketplace ingestion, MOFIS, and
MediaAsset integrations — per the shell scope agreed in `#dms-mdm`.
Contact/Vehicle/Transaction — issues #4 through #6, each an independent PR
against this foundation. Real IdP integration is still unselected —
`app.core.auth.create_access_token` remains a placeholder issuer for
tests/local dev only, not exposed over HTTP; issue #2's `POST /v1/dealerships`
+ `POST /v1/dealerships/{id}/users` create the tenant/user *records*, not
credentials — see the PR notes for how the first platform_admin token is
minted in the shell. Dealer groups (WP-3 PR-1, `DealerGroup`) landed; a
multi-dealership switcher and per-user memberships are still explicitly
deferred to WP-3 PR-3. Per-capability permissions (WP-2 PR-2) landed — see
`app.core.permissions.CAPABILITY_MATRIX`.
