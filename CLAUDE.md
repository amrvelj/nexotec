# Nexotec — working rules

Swiss automotive Dealer Management System. FastAPI + Postgres + React SPA (Mantine,
TanStack Query/Table/Virtual, Lucide).

**Quality before speed.** This product is meant to last. Where a shortcut and a correct
implementation disagree, take the correct one and say what it costs. Do not cut scope, skip
a migration, or lower a bar to protect a date — no date in this project outranks getting it
right.

## What this file is

- Rules true in **every** session. Rulings for one area
  live in `.claude/rules/` and load when you read a file there. Workflows are skills
  (`/ticket`, `/verify`, `/spec-review`, `/architect`, `/drift-audit`). Enforcement is hooks
  that block — `.claude/README.md` explains each gate.
- **No build status.** What is built is in the code; what is planned or open is in Notion
  (Build Sequence, Gap Analysis, Kanban). Status tables have gone stale everywhere, Notion's
  included — check the code before relying on any "built" / "not built" claim.
- These files are summaries and go stale: before building against a ruling they
  cite, read the ADR or PRD section behind it. There is exactly one CLAUDE.md, at the root.

## Authority

Notion is binding; this file and the rules summarise it. **Where they disagree, Notion wins —
stop and say so.** If the disagreement is in what your change touches, correct the file in the
same PR (the reviewer checks); otherwise file a Kanban ticket with the replacement text.

- Target Architecture — binding; its ADR log is the authority on decisions
  https://app.notion.com/p/3b73e79334dd810faf92dddf9268d29b
- UI/UX Specification — the one UI page; wins over a module PRD on presentation
  https://app.notion.com/p/3b53e79334dd81b2a18ed1540054d175
- Build Sequence https://app.notion.com/p/3b73e79334dd810496a7f7342ba86f13 ·
  Gap Analysis https://app.notion.com/p/3b73e79334dd81cbb181f85d58471d52 ·
  Risk Register https://app.notion.com/p/3b73e79334dd8164a502cd06520b7993
- Kanban board — every change has a ticket https://app.notion.com/p/3cf3e79334dd80f69bb8c2e6a19481ef
- PRDs: `Contacts` https://app.notion.com/p/3b53e79334dd80c4a7e2e92fc3a85986 · `Vehicles` https://app.notion.com/p/3b73e79334dd81028e76f3bdd24beeff
  · `Stock` https://app.notion.com/p/3bb3e79334dd8073be48d91997001fae · `Sales v2` https://app.notion.com/p/3bb3e79334dd80cd89eee23899f031e6
  · `Configurator` https://app.notion.com/p/3cf3e79334dd80c4af05ddb042da7d9d · `Dealer Administration` https://app.notion.com/p/3e13e79334dd815c8c87ea2467c0e6bc
  · `Authentication & Identity` https://app.notion.com/p/3e13e79334dd81e5ab31fe5d8b2ba8bd
  · `Integrations & API Credentials` https://app.notion.com/p/3b73e79334dd8122bea0daa6b2b92df8

Otherwise read Notion only when these files do not cover your decision. The
Target Architecture's "Roadmap to the target" table (Stages A–F) is superseded by ADR-015.

## Commands

- Once per checkout (main, worktree, every cloud session): `scripts/dev/bootstrap` — its own `.venv`,
  `npm ci`, its own test database (a worktree also gets a dev database copied from the main one; a cloud session first
  starts its Postgres). PATH and `pytest` already point at this checkout's `.venv` and test database. Never call another checkout's `.venv`: its editable install runs that checkout's code.
- The check the push gate trusts: `scripts/dev/check` (lanes chosen from the diff;
  `--full` runs all; `--fast` is the SQLite lane and records nothing)
- Tests: `pytest` — Postgres, the lane of record. One test: `pytest tests/<context>/test_x.py::test_name`
- Migrations: `alembic upgrade heads` — plural: one chain per context (ADR-015); `head`
  fails or silently applies one context only
- Backend: `ruff check app tests scripts` · `python -m mypy app scripts` (as a module, not the bare
  binary) · `lint-imports`
- Frontend: `npm run lint --prefix frontend` · `npm run build --prefix frontend` ·
  `npx vitest run` in `frontend/apps/dms` or `frontend/packages/ui-kit`
- API types: `make generate-frontend-types` — `schema.d.ts` is generated, never edited or read whole: `scripts/dev/api-type <Name|/v1/path>`
- Run it: the desktop preview (`.claude/launch.json`; stop Docker's `app` first, both want :8000), or `make up`
- Gates: `scripts/dev/gate status` shows what the push and the hand-over still need

CI (Route B): the merge gate is the session's `scripts/dev/check`; GitHub runs `pr-light` (`pr.yml`) per PR, drafts too, and the full suite nightly on `main` (`test.yml`; a red night opens an issue).

## How we work

- Ticket work runs through `/ticket KAN-n` — also when Anto asks for a ticket in words. Work without a ticket is a spike: say so, and push it only when Anto asks (it gets a ticket then).
- **Business questions go to Anto; technical decisions are yours, as architect** (Anto, 2026-11-10; ADR-126). Business: what a dealer or user sees or can do ·
  scope and priority · price, cost, money · legal, tax, compliance, contracts (auto-i-dat's included) · retention and privacy · anything changing a ruling of his.
  Technical: structure, boundaries, patterns, migrations, tooling, refactoring with no visible change — show the plan, decide, record it as an ADR in the Target
  Architecture when it is one, tell Anto in one plain sentence, do not wait. Mixed: decide the technical part, ask the business part. Asking: Anto present → a pop-up choice (AskUserQuestion: options, recommendation, what each costs);
  nobody present (scheduled run, cloud session, a question already unanswered) → a callout atop the ticket (question, options, recommendation, work so far, branch), Status **Anto Review**, stop that ticket once the rest is done.
- A ticket needs Anto at the desk, no question (a preserved or setup edit, his sign-in, password or click elsewhere, he asked to watch) → Status **Attended Session**, property Yes, a new ticket too; only Anto starts it.
- Small PRs. A large change ships as a numbered sequence, each mergeable with green CI.
- A decision taken while building is an ADR in the Target Architecture, not a PR comment. A defect or open question found while building gets its own Kanban ticket at once.
- **Work is not done when the code merges:** the module PRD's status says what shipped and the
  Gap Analysis cites the new head — every time, whether or not the ticket names them; make those edits in the same session.
- **Notion writes need no click from Anto** (his ruling, 2026-10-11): write directly, and say in one plain sentence which page changed and how. Edit spec pages in place: if an `old_str` no longer matches, re-fetch and edit what is there, never replace the page.
- Commit messages and PR descriptions are claims. Never round a partial up: say which exit criteria are met and which are **not**, and what you did not verify.
- "Verified" means a check you ran, on this code — and a screenshot: the changed screen; for a
  fix, the reproduction that no longer reproduces; for work with no screen of its own, the
  nearest visible artefact. "None exists" is said in one line, never assumed. The hand-over
  gate enforces both.
- Code work happens in a worktree or a cloud session. The main checkout stays on `main`, clean.
- No secrets in the application database, only references into the secrets manager — except a user's
  own TOTP seed (`EncryptedString`, returned to that user once, at enrolment; ADR-099). Secrets are never logged (dev's mail log aside) and never returned otherwise.

## Where we are

**One deployable, one database — deliberately.** ADR-001 makes microservices the destination;
ADR-015 rules that extraction happens when a trigger fires, not on a schedule: a context needs
independent scaling · a different retention or data-residency regime · another context's deploys
keep breaking it · engineering headcount reaches three · a provider licence demands process
isolation. Until then we build **hard seams inside one application** — no second deployable,
second database, service template, broker or top-level `services/` directory. A trigger fired? Say so; do not act.

## The thirteen bounded contexts

Lowest layer first (ADR-131, ADR-211); peers: parts and inventory, aftersales and sales, reporting and compliance (on top, consuming events only).

| Context | Owns |
|---|---|
| `platform` | tenants/dealers, users, auth, roles, module entitlements, feature flags, reference data, locations, document templates, standard texts, branding, UI translations, staff notifications |
| `planning` | resources, bookings, blocks (ADR-211, ADR-221) |
| `integration` | the integration registry (connections, write-only secret refs, entitlements, call log, retention) + provider-gateway adapters; AI (ADR-181) |
| `vehicle` | physical vehicles, catalogue, plates, odometer, custody, provenance, the configurator |
| `contact` | contacts (**group-scoped**, ADR-014), contact channels (ADR-067), external IDs, duplicates/merges, `VehicleParty` |
| `valuation` | the standalone valuation application (ADR-066), tenant-private (ADR-029) |
| `inventory` | stock items, pipeline vehicles, reservation, Wagenbuch, marketplace publishing |
| `parts` | units, article groups, reasons, the supplier's parts data, the article; *(to come)* stock, purchase orders |
| `sales` | offers and contracts, pricing build-up, trade-ins, the offer workspace, documents |
| `aftersales` | service orders, the car's stay, labour (ADR-213) |
| `finance` | *(stub)* invoicing and payment matching — **not a ledger** (ADR-037) |
| `reporting` | projections from events (public stock) |
| `compliance` | *(stub)* audit, revDSG, retention |

Stubs keep every context in the contract: never delete one or put its concerns elsewhere.

## Non-negotiable rules

1. **One writer per fact.** Every piece of data has exactly one owning context.
2. **No cross-context foreign keys, joins, queries or shared tables.** Another context's ID is a
   plain `GUID` with an owner comment, a denormalised label and `labelRefreshedAt` (the three-column
   pattern); its data comes from a `public` function — in `app/` only `reconciliation.py` reads across (ADR-107).
3. **No cross-context imports** — `<context>.public` is the only door (what makes ADR-015 safe), handing out functions, enums and plain values, never a mapped class (ADR-162).
   import-linter enforces it in CI with **no suppression mechanism**, in any contract; `test_import_contracts_cover_every_module.py`
   fails on a module its contract omits. Moving a boundary is an ADR, not an ignore entry. Calls go
   only **down** the layers (`test_context_dependency_direction.py`).
4. **Every state change others care about goes through the transactional outbox** — business
   row and outbox row in *one local transaction*. Never a dual write.
5. **Events are facts in the past tense, never commands.** `vehicle.odometer.recorded`, not
   `updateVehicle`.
6. **Every consumer is idempotent** by `eventId` against a processed-events table. Delivery is
   at-least-once.
7. **Tenant scope comes from the token, never from a path or body parameter.** Cross-tenant
   reads return **404, never 403** — a 403 confirms the record exists. The one exception,
   group-scoped reads (ADR-014), lives only in the files `test_no_ambient_group_read.py`
   allow-lists (`get_group_read_or_404` in `app/core/tenancy.py` among them); a new one is an
   ADR plus an allowlist entry, never an ambient relaxation of the tenant filter.
8. **Cross-cutting code lives in `app/core`**, written as if it were already an external
   package — no imports back into any bounded context.
9. **Postgres is the test database of record** (ADR-011). SQLite may run as a fast local lane;
   it never counts as verification and never gates a merge.
10. **Distributed integrity is monitored, not assumed.** Nightly reconciliation, dead-letter
    queues with alerting, sync-age alarms — in v1, never "later".
11. **No user-facing request needs more than two synchronous hops.** A third hop means a
    projection is missing, not that a call should be added.
12. **A write spanning two contexts is a call with a compensating action, never a shared
    transaction** (ADR-047) — each side commits its own work. It would work today because everything
    shares one database; that is why it is forbidden. The import-linter cannot catch it; `test_adr_047_no_shared_transaction.py`
    does (its ruled exceptions: `tests-architecture.md`). A contact merge reaches Sales only through `contact.merged`.

## Preserve verbatim — already correct, do not "improve"

Edits to these `app/core/` files ask Anto first, whichever tool makes them.

- `tenancy.py` — 404-not-403 scoping, and `get_group_read_or_404`, which authorises *before*
  the row lookup · `auth.py::get_current_principal` — tenant from token
- UUIDv7 primary keys (`uuid7.py`, `base.py`) · `version` + `If-Match` optimistic concurrency
  (`concurrency.py`) · POST idempotency keys (`idempotency.py`) · cursor pagination with count
  threshold (`pagination.py`)
- The error taxonomy (`errors.py`) — 400/401/403/404/409/422, one body shape · `CamelModel`,
  camelCase JSON over snake_case Python (`schemas.py`) · the append-only audit log (`audit.py`; one rewrite: ADR-121)
- The outbox and consumer harness (`outbox*.py`, `consumer.py`, `processed_event_model.py`)
- `EncryptedString` (`types.py`) + config that refuses to start without the key (`config.py`). Used by
  `contact.tax_id`, the integration call payload, `mfa_totp.secret` (ADR-099) and `push_subscription.p256dh`/`auth` (KAN-216; storage open with Anto)

## API conventions

Path-versioned `/v1` · camelCase JSON and query parameters (the legacy snake_case ones, frozen in `test_query_parameters_are_camel_case.py`,
gain a camelCase alias when their endpoint is next touched, or retire on KAN-461's list-query layer, KAN-753) · cursor pagination · `If-Match` on every mutation of a versioned entity
(reasoned exceptions: `test_versioned_mutations_take_if_match.py`) · `Idempotency-Key` honoured, never required, on every POST (exemptions:
`test_every_post_accepts_idempotency_key.py`) · OpenAPI per service (one today). A newly required request field is a breaking contract change: it needs an explicit decision, never a side effect of a fix.

## Domain rules that apply everywhere

Each line ends in the `.claude/rules/` file that holds the detail.

- **Tenant** (ADR-014): group → dealership → location; the **dealership** is the tenant, **Betrieb** in the UI, `dealership` in table and code (D-A-10); contacts are group-scoped (`group_id`), stock and contact history dealership-owned but readable group-wide; cost, margin, commission, discount, trade-in purchase price and valuations stay private to the legal entity; all writes require switching the active dealership — `platform-users.md`.
- **One administration surface (A-RULE-0):** every setting a dealership owns is configured in Dealer Administration; no module ships its own settings screen — `platform-admin.md`.
- **Vehicle identity:** a licence plate is never an identifier — `vehicle-mdm.md`.
- **VAT** (ADR-057; ADR-212 limits it to vehicle sales, only `aftersales` and `parts` show net): one price, gross CHF incl. MwSt; no net line or VAT breakdown on screen; **there is no `vatTreatment`** — no field, enum, column, badge or switch, anywhere (`test_no_vat_treatment_field.py`) — `sales-pricing.md`.
- **i18n:** DE, FR, IT, EN are all first class, reference data included; no user-visible string is hardcoded; the contact's correspondence language is not the user's UI language — `ui-i18n.md`.

## Reference material outside the repository

The Nexotec Drive folder — quote it: `"/Users/antomrvelj/Library/CloudStorage/GoogleDrive-mrvelj.anto@gmail.com/Meine Ablage/1. Persönlich/11. Arbeit/Anto/Nexotec"`:
the UI prototype (`.claude/rules/ui.md`), auto-i-dat PDFs, dated reports. Opened only when a task names it; a cloud session cannot reach it — say so instead of guessing.
