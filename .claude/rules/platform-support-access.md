---
paths:
  - "app/core/impersonation.py"
  - "app/platform/identity/session_guard.py"
  - "app/platform/identity/api/support_sessions.py"
  - "app/platform/identity/services/support_sessions.py"
  - "app/platform/identity/schemas/support_session.py"
  - "app/platform/identity/models/support_session.py"
  - "app/platform/identity/api/platform_staff.py"
  - "app/platform/identity/services/platform_staff.py"
  - "app/platform/identity/schemas/platform_staff.py"
  - "tests/platform/test_kan221_*.py"
  - "frontend/apps/dms/src/shared/supportSession/**"
  - "frontend/apps/dms/src/modules/admin/components/supportSessions/**"
  - "frontend/apps/dms/src/modules/admin/pages/SupportSessionLogPage*"
  - "frontend/apps/dms/src/modules/admin/pages/PlatformUsersPage*"
  - "frontend/apps/dms/src/modules/admin/pages/SupportSessionScreens*"
  - "frontend/apps/dms/src/layout/DmsShell.supportSession*"
  - "app/platform/identity/services/support_session_grid.py"
  - "tests/platform/test_kan1231_*.py"
  - "tests/platform/test_kan947_*.py"
---
<!-- Maintainer note. Dealer Administration D-A-05, D-A-24, FR-A-15, FR-A-17, FR-A-18; ADR-188, ADR-194, ADR-200.
Cut from platform-users.md by KAN-221 PR-6 (2026-11-21), its budget being full. Last verified against main@e3ef324 (2026-12-21). -->

# Support access and platform staff (KAN-221)

- **The record:** `support_session` — `POST /v1/platform/support-sessions` (staff with a second
  factor, never under `acting_for`; not a platform_admin, a user of the platform tenant, oneself or an inactive user — 422
  `support_target_*`; one running
  session per staff member; a reason is mandatory; 60 minutes), `…/{id}/end` (the staff member or
  the user; anyone else 404). Past `expires_at` every read says `timeout`; the nightly
  `platform.support_sessions.close_expired` writes it into the row. **Grants nothing yet: PR 3
  (the `acting_for` token) is not merged** — nothing sets `Principal.acting_for` (`auth.py`), so the
  staff side of the banner read and FR-A-17's refusals below are wired but never fire until it lands
  (preserved `auth.py`/`audit.py`: attended session only). Its token names the user's Betrieb as tenant:
  `reaches_work_of` opens that Betrieb's work to it and no other's (KAN-1711, `platform-commissioning.md`).
- **Logs:** `GET /v1/dealerships/{id}/support-sessions` (the manager, own Betrieb; another is 404)
  and `GET /v1/platform/support-sessions` (staff; `dealershipId`, `staffUserId`), each on the list-query
  layer (KAN-1231): `SUPPORT_SESSION_COLUMNS` in `identity/services/support_session_grid.py` (the Betrieb's
  log without `dealershipName`: sorting or filtering by it there is 422), a `…/grid-schema` beside each
  list, `filter=` through `parse_list_query`, «Stand» and «Beendet» bound to the request's `now`; the
  platform-wide log runs under the named `PlatformStaffScope` (ADR-388), never an empty scope; `sort` over every
  column (`startedAt:desc` = newest first, the screens' order); `endedAt` sorts the end the log
  shows — a timeout not yet closed at its `expires_at`, a running session last (KAN-786); `state` sorts running,
  ended by staff, by the user, timed out, and `staffName`/`targetUserName`/`dealershipName` the names as the cells
  show them (the platform log only for `dealershipName`), read at request time in the word order, never copied
  (KAN-947). Every start and end is
  also an audit row on the Betrieb — the staff member or the user as actor, a timeout a system write.
- **The banner:** `GET /v1/me/support-session` (the session running on the caller — the user it
  supports, or the staff member under `acting_for`), polled on focus and each minute as a
  background request (no Web Push adapter). A **persistent** banner in the shell's one notice slot
  (ADR-084, `ui-shell.md`): staff, reason, end time, «Sitzung beenden»; no dismiss; the user ends it.
  The read and the ending pass the confining gates (`session_guard._support_session_path`): a
  session that owes a factor and a manager under the legal hold still see and end it.
- **Platform users** (`/v1/platform/staff`, ADR-188, ADR-200): grant = a staff account in the platform
  tenant, invited; revoke (reason, If-Match) = its deactivation, or the role taken off a legacy holder
  (`staff_role_is_the_only_role` when it is their only one); never oneself
  (`platform_admin_self_revoke`), never the last active holder (`last_platform_admin`). Both need a
  second factor and are refused under a support session.
- **FR-A-17** (ADR-194): `core/impersonation.py` answers 403 `impersonation_excluded` on the routes
  `test_kan221_impersonation_exclusions.py` names (a new credential, MFA, manager-flag, secret,
  staff-role or impersonation route joins it), on a PATCH of `isDealerManager`/`email`, a new
  manager and a connection's `config`. The user gets `security.impersonation_started`/`_ended`, the
  manager nothing (D-A-24).
- **Ruling (Anto):** full write from the start, no elevation step; `sub` = staff, `actingFor` = the
  user, **both audited, never the dealer as actor**; 60 minutes; a mandatory reason; a persistent
  banner the user ends; no manager notification; no "View as".
