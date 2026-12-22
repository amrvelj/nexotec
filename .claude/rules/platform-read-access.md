---
paths:
  - "app/platform/organisation/*/role_read_access.py"
  - "tests/platform/test_kan872_*.py"
  - "app/core/private_figures.py"
  - "tests/architecture/test_module_routers_carry_read_gate.py"
---
<!-- Maintainer note. KAN-872 PR-2, PR-3; ADR-348, ADR-349, ADR-370. Split out of platform-permissions.md (KAN-872,
2026-12-11). Last verified against main@e3ef324 (2026-12-21). -->

# What each role may read (KAN-872, ADR-348, ADR-349, ADR-370)

- `role_read_access` (Betrieb × role × `ReadModule`: «darf lesen», «mit Preisen»); no row = the
  matrix (`default_read_setting`: «mit Preisen» only when the role reads the module's
  `PRICE_ROWS` too — finance on Werkstatt reads «ohne Preise»). Kontakte and Fahrzeuge are always
  readable; the manager and staff read everything. A default reading only part of a module (today
  Werkstatt for parts, auditor, finance) is reported `isPartial`; stored, «darf lesen» opens all.
- `require_read` of a `READ_MODULE_ROWS` row and the router gate `require_module_read` (after the
  entitlement gate; `test_module_routers_carry_read_gate.py`) ask platform's registered reader —
  403 on every route of a closed module, writes too. `read_settings_of` reads once per session
  (memoised on `db.info`; the writers forget it). A route showing a private figure asks
  `may_read(..., settings=read_settings_of(db, principal))` (an article line's cost, a part's
  purchase price; the order history leaves the cost out).
- API `GET/PUT/DELETE /v1/dealerships/{id}/read-access[/{role}/{module}]`, matrix row
  `dealership_users`; PUT carries the cell's whole state, DELETE puts it back to the default; both
  audited, no If-Match. Copied from a sister Betrieb (`role_read_access` subset, stored cells only).
- **«Ohne Preise» withholds the private figures** (PR-3, ADR-370): a figure is marked once in its
  response schema, `Annotated[X | None, STOCK_FIGURE]` (`SALES_`, `WORKSHOP_`, `MARGIN_`,
  `VALUATION_FIGURE`, declared in `app/core/permissions.py` over `app/core/private_figures.py::PrivateFigure`), an untyped block by key
  (`PrivateFigureKeys`: the sales versions' snapshot, pricing, trade-in), and serialised as `null`
  while the module gate's async sub-dependency `withhold_private_figures` says the reader has a
  module the mark names «ohne Preise» or closed. A new figure-like field is marked or listed public,
  a new untyped block on a module's route keyed or declared, each with its reason
  (`tests/platform/test_kan872_private_figures.py` walks every route); a route answering one passes
  a module gate. `set_valuation_ref`'s kept answer is dumped inside `full_figures()`;
  `IdempotentRoute` replays the body it sent, withheld or not. The SPA reads «—» for null and
  tells «bought» by `purchaseDate` (`purchaseBooked`), never by the price.
- **«Darf lesen, ohne Preise» is stored only for a role that writes no row of the module** (422
  `read_without_prices_writer`): a writer would send the nulls back and erase the figures — what it
  may do is Anto's question on KAN-872. It does not close one case: a user holding a reader role
  set «ohne Preise» and a writer role whose cell for that module is closed reads without prices and
  still writes. The audit log (`audit_logs`) is outside the setting.
- **A withheld figure neither sorts nor filters:** a grid column carries its field's mark
  (`ColumnSpec(figure=…)`), and `app/core/list_query.py` refuses it while withheld (422
  `field_withheld`) — a sort, a bracketing filter and the cursor's sorted value would give it back.
- The session's `readableModules` (module + price flag) sits beside `writableCapabilities`, which
  drops a closed module's rows. It does not yet ask the entitlements (PR-4). The SPA reads it through
  `auth/useReadsWithPrices.ts` (presentation only: whether a private figure's row is drawn; first user the car page's
  cost basis and margin, KAN-1265).
