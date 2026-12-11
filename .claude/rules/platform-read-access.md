---
paths:
  - "app/platform/organisation/*/role_read_access.py"
  - "tests/platform/test_kan872_*.py"
  - "tests/architecture/test_module_routers_carry_read_gate.py"
---

# What each role may read (KAN-872, ADR-348, ADR-349)

- `role_read_access` (Betrieb × role × `ReadModule`: «darf lesen», «mit Preisen»); no row = the
  matrix (`default_read_setting`: «mit Preisen» only when the role reads the module's
  `PRICE_ROWS` too — finance on Werkstatt reads «ohne Preise»). Kontakte and Fahrzeuge are always
  readable; the manager and staff read everything. A default reading only part of a module (parts,
  auditor on Werkstatt: orders, not the planner) is reported `isPartial`; stored, «darf lesen» opens all.
- `require_read` of a `READ_MODULE_ROWS` row and the router gate `require_module_read` (after the
  entitlement gate; `test_module_routers_carry_read_gate.py`) ask platform's registered reader —
  403 on every route of a closed module, writes too. `read_settings_of` reads once per session
  (memoised on `db.info`; the writers forget it). A route showing a private figure asks
  `may_read(..., settings=read_settings_of(db, principal))` (an article line's cost, a part's
  purchase price; the order history leaves the cost out).
- API `GET/PUT/DELETE /v1/dealerships/{id}/read-access[/{role}/{module}]`, matrix row
  `dealership_users`; PUT carries the cell's whole state, DELETE puts it back to the default; both
  audited, no If-Match. «Darf lesen, ohne Preise» is refused (422) until PR-3 withholds the
  private figures. Copied from a sister Betrieb (`role_read_access` subset, stored cells only).
- The session's `readableModules` (module + price flag) sits beside `writableCapabilities`, which
  drops a closed module's rows. It does not yet ask the entitlements (PR-4).
