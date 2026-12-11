---
paths:
  - "app/core/permissions.py"
  - "app/platform/identity/services/user.py"
  - "app/platform/identity/services/user_common.py"
  - "app/platform/identity/services/membership.py"
  - "app/platform/identity/schemas/user.py"
  - "app/platform/identity/schemas/auth.py"
  - "app/platform/identity/api/auth.py"
  - "tests/platform/test_permission*.py"
  - "tests/platform/test_writable_capabilities.py"
  - "app/platform/organisation/*/role_read_access.py"
  - "tests/platform/test_kan872_role_read_access.py"
  - "tests/architecture/test_module_routers_carry_read_gate.py"
  - "tests/fixtures/permission_matrix.json"
  - "tests/platform/test_user*.py"
  - "tests/platform/test_memberships.py"
  - "tests/platform/test_report_platform_admins_homed_in_dealerships.py"
  - "scripts/*_platform_admins_*.py"
  - "frontend/apps/dms/src/auth/gatedCapabilities.ts"
  - "frontend/apps/dms/src/**/useCanWrite*"
  - "frontend/apps/dms/src/pages/UsersListPage*"
  - "frontend/apps/dms/src/components/users/**"
---
<!-- Maintainer note. D-A-03, D-A-18, the PRD's permission matrix; ADR-061, ADR-104. From
platform-users.md (KAN-615). Last verified against main@ddd3bda (2026-12-07). -->

# Roles and permissions (D-A-03)

- `User.access_roles` plus the manager flag; who may hold or grant `platform_admin`:
  `platform-staff-role.md`.
- Capabilities, not role checks: `Capability(read_roles, write_roles, manager_can_write,
  manager_can_read)` in `app/core/permissions.py`; `require_read`/`require_write` check
  platform_admin, then the roles, then the manager flag. `read_roles=None` = any role; an empty set
  = manager only; an empty `write_roles` = staff or the manager, unless
  `manager_can_write=False` ("Nobody", platform-only, self-only rows).
  `tests/fixtures/permission_matrix.json` mirrors the PRD's matrix; `test_permission_matrix_mirrors_prd.py`
  fails on any difference (a row may declare `enforced_write` + a `deviation` ticket).
- **The SPA learns what it may offer from the session** (ADR-104): `LoginResponse.writableCapabilities`
  (login, `/auth/me`, switch) lists the rows the user may write in the active Betrieb; `useCanWrite`
  **hides** an action outside it (disabled-with-reason stays for state, ADR-061) — the action only,
  never what the role may read. Screens ask by row name (`src/auth/gatedCapabilities.ts`), never a
  role table.
- **Money rows exclude the technician** (KAN-869): stock, sales, valuation rows read `_NOT_TECHNICIAN`; routers
  gate with `require_read` (`test_technician_reads_no_money.py`).
- **Reading is the Betrieb's setting** (KAN-872, ADR-348): `role_read_access` (role × `ReadModule`; no
  row = the matrix); `require_read` of a `READ_MODULE_ROWS` row and the router gate
  `require_module_read` ask platform's registered reader — 403 on every route, writes included.
- No policy limits in v1 (D-A-18): no `dealer_policy_limit`, screen or row.
