---
paths:
  - "app/platform/identity/services/user.py"
  - "app/platform/identity/services/user_common.py"
  - "app/platform/identity/services/membership.py"
  - "app/platform/identity/schemas/user.py"
  - "app/platform/reconciliation.py"
  - "tests/platform/test_user*.py"
  - "tests/platform/test_memberships.py"
  - "tests/platform/test_report_platform_admins_homed_in_dealerships.py"
  - "scripts/*_platform_admins_*.py"
  - "frontend/apps/dms/src/modules/admin/pages/UsersListPage*"
  - "frontend/apps/dms/src/modules/admin/components/users/**"
  - "frontend/apps/dms/src/shared/UserAvatar.tsx"
---
<!-- Maintainer note. D-A-03; KAN-221, KAN-764. Split out of platform-permissions.md by KAN-877
(2026-12-01): app/core/permissions.py does not need it. Last verified against main@e3ef324 (2026-12-21). -->

# The staff role (`platform_admin`)

- `platform_admin` is Nexotec staff only: only a
  `platform_admin` principal may grant or remove it or edit a user who holds it (403 otherwise). A
  `platform_admin` gets no sister membership and a member cannot get the role (422);
  `scripts/report_platform_admins_homed_in_dealerships.py` (exit 1) and the nightly reconciliation
  (KAN-764) report one homed in a Betrieb, never fix.
  KAN-221: granted only in the platform tenant, held by all there (422); legacy move:
  `scripts/move_platform_admins_*`.
