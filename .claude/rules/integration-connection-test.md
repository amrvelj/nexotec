---
paths:
  - "app/integration/errors.py"
  - "app/integration/api/connections.py"
  - "app/integration/api/providers.py"
  - "app/integration/models/connection.py"
  - "app/integration/models/entitlement.py"
  - "app/integration/schemas/connection.py"
  - "app/integration/services/connection_list.py"
  - "app/integration/services/connections.py"
  - "app/integration/services/demo_providers.py"
  - "app/integration/services/entitlement_probes.py"
  - "app/integration/services/gateway.py"
  - "app/integration/services/providers.py"
  - "app/integration/services/status.py"
  - "tests/integration/test_integration_entitlement_probes.py"
  - "tests/integration/test_integration_test_connection_failures.py"
  - "tests/integration/test_kan918_*.py"
  - "tests/integration/test_kan1637_*.py"
  - "frontend/apps/dms/src/modules/admin/components/ConnectionTest.tsx"
  - "frontend/apps/dms/src/modules/admin/pages/IntegrationDealerView*"
  - "frontend/apps/dms/src/i18n/locales/*/integrationsList.json"
---
<!-- Maintainer note. ADR-251 (KAN-918), ADR-502. Split out of vehicle-gateway.md (which loads beside
this file, and was at its size limit) by KAN-1637 (2026-12-27). -->

# «Test connection» and what a dealer reads of a connection

- **«Test connection»** (`gateway.test_connection`), for the identAPI: discovery + token + captions + one
  documented probe per licence option (`ident_basis`, `ausstattung`, `bewertung`, `vin`, `pneu`,
  `energielabel`), each **the request its feature sends** with auto-i's public OpenAPI try-me example
  (KAN-918, ADR-251): 200/404 = granted; **a refusal (403, 400, 422) is no licence statement** — that document
  calls no 403 «not licensed» — so it, like a failure, leaves the entitlement row as it was; every outcome
  (granted / declined / failed, status, title) lands in `integration_entitlement_probe` and shows on the card
  as «Im Vertrag» / «Nicht prüfbar» / «Prüfung fehlgeschlagen». The clicking user is the actor; a refused
  login stops the probes and charges the breaker once (an over-quota user's does not). A marketplace has no
  test: 409 `connection_test_not_available`.
- **A dealer reads their own words, Nexotec staff the technical ones** (KAN-1637, ADR-502). A failure is
  stored twice: `last_error` (our English sentence, the HTTP status) and `last_failure`, a `ConnectionFailure`
  each exception class of `errors.py` names (`failure`). The API gives `lastError` and a probe's `httpStatus`
  and `providerError` to `platform_admin` only, null to everyone else; the dealer's card says
  `integrationsList.failures.<kind>`: what failed and what to do. **A new kind** = the enum, its exception, a
  migration (the CHECK), a sentence in four languages. NULL = passed, or failed before the kind was recorded.
- **The demo provider does not exist for a dealer on production** (KAN-1637): `services/demo_providers.py` is
  the one place that says so, from `DMS_ENVIRONMENT` (fails closed). A new dealer-facing read of providers or
  connections takes `connection_shown_to_dealers()` / `hidden_from_dealers()`. Staff see it everywhere;
  development, tests and staging keep it. On production a connection to it never answers, whatever its environment
  (KAN-1801): `call_capability` refuses before the adapter is built (`DemoProviderOnProductionError`, the test access's
  failure kind, audited `demo_refused_in_production`, no change on «Änderungen durch Nexotec»), and `resolve_adapter` builds none.
