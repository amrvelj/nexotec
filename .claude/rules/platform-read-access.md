---
paths:
  - "app/platform/organisation/*/role_read_access.py"
  - "tests/platform/test_kan872_*.py"
  - "app/core/private_figures.py"
  - "tests/architecture/test_module_routers_carry_read_gate.py"
  - "frontend/apps/dms/src/auth/*Reads*.ts"
  - "frontend/apps/dms/src/auth/moduleScreens.ts"
  - "frontend/apps/dms/src/shared/routes/RequireModuleRead.tsx"
  - "frontend/apps/dms/src/modules/admin/pages/ReadAccessPage.tsx"
---
<!-- Maintainer note. KAN-872 PR-2 to PR-4; ADR-348, ADR-349, ADR-370. Split out of platform-permissions.md (KAN-872,
2026-12-11). Last verified against main@baa16f5 (2026-12-25). -->

# What each role may read (KAN-872, ADR-348, ADR-349, ADR-370)

- `role_read_access` (Betrieb × role × `ReadModule`: «darf lesen», «mit Preisen»); no row = the
  matrix (`default_read_setting`: «mit Preisen» only when the role reads the module's
  `PRICE_ROWS` too). Kontakte and Fahrzeuge are always readable; the manager and staff read
  everything. A default reading only part of a module (today Werkstatt for parts and the auditor)
  is reported `isPartial`; stored, «darf lesen» opens all.
- **Finanzen reads every figure** (Anto, 24.12.2026): `FIXED_READ_ROLES` — its cell is «darf lesen,
  mit Preisen» in every module, Werkstatt in full (a stored cell's reading: every row with a
  reader). Nothing is stored for it: another state is 422 `finance_reads_every_figure`, its own
  state stores nothing; the read says `isFixed`. Platform `c8e4f1a2b7d9` audited and deleted the
  cells stored before (`role_read_access_reset`).
- `require_read` of a `READ_MODULE_ROWS` row and the router gate `require_module_read` (after the
  entitlement gate; `test_module_routers_carry_read_gate.py`) ask platform's registered reader —
  403 on every route of a closed module, writes too. `read_settings_of` reads once per session
  (memoised on `db.info`; the writers forget it). A route showing a private figure asks
  `may_read(..., settings=read_settings_of(db, principal))` (an article line's cost, a part's
  purchase price; the order history leaves the cost out).
- API `GET/PUT/DELETE /v1/dealerships/{id}/read-access[/{role}/{module}]`, matrix row
  `dealership_users`; PUT carries the cell's whole state, DELETE puts it back to the default; both
  audited, no If-Match. A cell says `withoutPricesAvailable`: the screen «Leserechte» (`ReadAccessPage.tsx`, beside
  Benutzer) keeps no role table. Copied from a sister Betrieb (`role_read_access` subset, stored cells only).
- **«Ohne Preise» withholds the private figures** (PR-3, ADR-370): a figure is marked once in its
  response schema, `Annotated[X | None, STOCK_FIGURE]` (`SALES_`, `WORKSHOP_`, `MARGIN_`,
  `VALUATION_FIGURE`, declared in `app/core/permissions.py` over `app/core/private_figures.py::PrivateFigure`), an untyped block by key
  (`PrivateFigureKeys`: the sales versions' snapshot, pricing, trade-in), and serialised as `null`
  while the module gate's async sub-dependency `withhold_private_figures` says the reader has
  **every** module the mark names «ohne Preise» or closed — the looser setting decides (Anto,
  24.12.2026, Q2: read with prices in one, a figure is shown everywhere). The customer's figures
  stay in Verkauf «ohne Preise» (Q3 A): the price, the totals, the trade-in credit and the discount
  granted are not marked; the trade-in's purchase price is. A new figure-like field is marked or listed public,
  a new untyped block on a module's route keyed or declared, each with its reason
  (`tests/platform/test_kan872_private_figures.py` walks every route); a route answering one passes
  a module gate. `set_valuation_ref`'s kept answer is dumped inside `full_figures()`;
  `IdempotentRoute` replays the body it sent, withheld or not. The SPA reads «—» for null and
  tells «bought» by `purchaseDate` (`purchaseBooked`), never by the price.
- **«Darf lesen, ohne Preise» is stored only for a role that writes no row of the module** (422
  `read_without_prices_writer`; Anto, 24.12.2026, Q1 A: who works in a module reads it with prices) —
  a writer would send the nulls back and erase the figures. The two-role case (a reader role «ohne
  Preise» beside a writer role whose cell is closed) is closed in `require_write`: a write of a
  `READ_MODULE_ROWS` row is 403 unless the person reads that module with prices, and
  `writableCapabilities` leaves the row out. The audit log (`audit_logs`) is outside the setting.
- **A withheld figure neither sorts nor filters:** a grid column carries its field's mark
  (`ColumnSpec(figure=…)`), and `app/core/list_query.py` refuses it while withheld (422
  `field_withheld`) — a sort, a bracketing filter and the cursor's sorted value would give it back. The served
  schema says `withheld`, and the grid leaves the column out (`shared/grid/gridSchema.ts::shownColumns`).
- The session's `readableModules` (`session_modules`) sits beside `writableCapabilities`, which drops a closed
  module's rows. It leaves out a module the Betrieb does not hold (`READ_MODULE_ENTITLEMENT`) and names the rows a
  partial default does not read (`unreadableCapabilities`).
- **The SPA follows it, presentation only:** `auth/moduleScreens.ts` maps each module screen to its module, row and
  licence, for the sidebar, the guard `RequireModuleRead` (a closed screen says so; never around `/workshop`), the
  global search, and `useReadsScreen` before a page reads, links or acts in another module — a new one asks it.
  `useReadsWithPrices` decides whether a private figure's row, column or total is drawn where no schema is served.
