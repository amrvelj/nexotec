---
paths:
  - "app/main.py"
  - "app/core/nul_guard.py"
  - "app/core/auth*.py"
  - "app/platform/identity/session_guard.py"
  - "app/platform/identity/api/auth.py"
  - "app/platform/identity/services/identity.py"
  - "app/platform/identity/services/auth_*.py"
  - "app/platform/identity/services/session_policy.py"
  - "app/platform/identity/models/auth_*.py"
  - "app/platform/identity/models/dealership_auth_config.py"
  - "tests/platform/test_auth.py"
  - "tests/platform/test_login.py"
  - "tests/platform/test_identity_*.py"
  - "frontend/apps/dms/src/auth/**"
  - "frontend/apps/dms/src/shared/routes/ProtectedRoute.tsx"
  - "tests/platform/test_kan1064_*.py"
---
<!-- Maintainer note. Auth & Identity PRD v1.1 (sessions), D-A-36. Moved out of platform-identity.md by
KAN-615 (app/main.py loads only this). Last verified against main@e3ef324 (2026-12-21). -->

# Sessions and the request guards

- **A NUL character** in path, query or JSON/form body is 422 `nul_character` before any route
  (`app/core/nul_guard.py`: refuse, never strip); at the login door it is the same 401 as every
  refusal (`platform-identity.md`).
- One `session` row per login. `enforce_live_session` (app-level in `app/main.py`) 401s a revoked,
  idle or expired row — the absolute end is **the next midnight Europe/Zurich** — and touches the
  row at most once a minute, never for `X-DMS-Background` requests (an unattended tab still idles
  out). Neither it nor the archive gate judges the cookie at the front door (`session_guard.is_front_door`: login, the MFA step, the password reset, invitation acceptance, logout, everything under `/v1/public/` — ADR-519) or outside `/v1/` (the SPA's files): an ended session's cookie never blocks a new sign-in, which replaces it (KAN-1064, ADR-312).
- Every session of the user is revoked by: suspension or deactivation, a change of roles, manager
  flag or membership (the claims live for the day), a password reset, an accepted invitation,
  staff `revoke-sessions` — each a `session_revoked` event.
- A Betrieb's `dealership_auth_config.session_*` (15–120 min, 1–12 h) shortens them; never staff's.
