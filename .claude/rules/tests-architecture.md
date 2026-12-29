---
paths:
  - "tests/architecture/**"
  - "frontend/apps/dms/src/architecture/**"
---
<!-- Maintainer note. Moved out of tests.md by KAN-615 (2026-11-13): the enumeration of what the
architecture tests guard became the directory itself; kept here is only what a test's name does
not say. ADR-249. Last verified against main@e3ef324 (2026-12-21). -->

# Architecture tests

`tests/architecture/` (and the SPA's `src/architecture/`) are rulings in executable form; the
file names say what each guards. Never weaken, skip or loosen one to make a change pass — the
change or the ruling is wrong; raise it. A new guard is proved red before it goes green. What
the names do not say:

- `test_adr_047_no_shared_transaction.py`: every cross-context call is classified and every
  cross-context write commits its own transaction. Exceptions by name only: number allocation
  (`platform.public.allocate_number`, ADR-109) and, in the separately scanned `scripts/`, the
  migration smoke test's two CI fixtures (ADR-140). A new one fails by name.
- `test_own_sessions_bind_the_engine.py` (KAN-893): a session of its own opens on the Engine through
  `app.core.own_session`, never on `db.get_bind()` (ADR-249; a Connection-bound caller's transaction would swallow its commit).
- `test_every_post_accepts_idempotency_key.py`: the nine ratified exemptions are logout,
  switch-dealership and the seven unauthenticated front-door POSTs; a new one is Anto's ruling
  by name.
- `test_versioned_mutations_take_if_match.py`: every PATCH/PUT/DELETE and every POST on an
  existing entity, unless listed with why; a PATCH/PUT/DELETE exemption must name an
  unversioned model.
- `test_no_password_credential_storage.py`: password-shaped columns live only in the allow-listed
  credential tables (`credential`, and the reserved terminal-PIN table `device_technician_pin`,
  ADR-028); a third realm is an ADR (D-A-07).
- `test_kan827_decimal_request_fields_are_strings.py` (ADR-217): every `Decimal` in a request body is
  `DecimalStr` (`app/core/validators.py`) — a JSON number is 422 `decimal_string_type`; an exponent,
  spaces or a separator 422 `decimal_string_format`; «12.» and «.5» are accepted. Query parameters are not walked: a URL is text and
  reaches `Decimal(str)` exactly. A request reusing a read model redeclares its decimals as
  `DecimalStr` (`VehicleSpecBlockInput`); the read model keeps `Decimal`.
- `test_sales_routers_carry_entitlement_gate.py`: every route of a sales, inventory or valuation
  router behind the `sales` gate, the configurator's two behind «Sales or Aftersales»
  (`require_any_entitlement`, KAN-862), every planning route behind `aftersales`
  (ADR-221), every `app.aftersales.api` route behind `aftersales` (KAN-810) but the public `public_booking` (none, ADR-519), every `app.parts`
  route behind `aftersales` and the switch's routers behind `parts` too (ADR-258) — and no other route.
- `test_public_routes_have_no_principal.py` (KAN-1504, ADR-519): every route without a principal, listed with
  its reason; a `/v1/public/` route takes only `pageCode` in its path and no id (UUID or `*Id`) anywhere.
- `test_standard_text_writes_are_the_managers.py`: every standard-text write behind
  `require_write("standard_texts")` alone — no delegation beside the matrix (KAN-914).
- `test_catalogue_browse_asks_the_provider_at_most_once.py`: a fresh brand tree sends nothing, an
  absent or stale one one request; the filtered list and distinct facets are never asked; the page
  size is ours (≤ 25); no catalogue query in a loop, none allow-listed (ADR-112 as amended, KAN-892).
- `test_no_bulk_catalogue_retrieval.py` also refuses a daily job reaching a vehicle-data provider
  through the gateway, and any other provider outside two ruled exceptions — the Business Profile
  `drift_check` and `horizon_push`, per binding, never a catalogue (KAN-798, ADR-205 amended); each
  exception must resolve Google in its fixture (a connected-account revoker is no gateway provider).
- `test_no_real_provider_account_values.py` names the values it refuses by hash only — never
  put a value in the guard.
- `test_context_dependency_direction.py`: calls go only down the layers (ADR-131); its debt list
  is empty and never gains an entry. `test_import_contracts_cover_every_module.py`: a context's contract forbids every
  module but `public`, a new top-level module included.
- `test_migration_seed_sources_are_frozen.py`: a change to a frozen seed source is a new data
  migration; never update a digest (`migrations-seeds.md`).
- `test_kan1048_sqlite_lane_markers.py` finds a bare `DISABLE TRIGGER` in a string or f-string, via
  `text()`, `exec_driver_sql()`, a helper the test calls (KAN-1215) or a fixture it uses —
  a parameter, `usefixtures` or autouse, up the `conftest.py` tree; `Test…` class methods included (KAN-1218).
