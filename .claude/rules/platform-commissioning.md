---
paths:
  - "app/platform/organisation/services/entitlement.py"
  - "app/platform/organisation/services/staff_reason.py"
  - "app/platform/organisation/services/bank_account.py"
  - "app/platform/organisation/services/dealership_settings.py"
  - "app/platform/administration/*/staff_change*.py"
  - "app/planning/api/resources.py"
  - "app/aftersales/api/service_packages.py"
  - "app/parts/api/master_data.py"
  - "tests/cross_context/test_kan914_*.py"
  - "tests/platform/test_kan914_*.py"
  - "frontend/apps/dms/src/components/staffChanges/**"
  - "frontend/apps/dms/src/i18n/locales/*/staffChanges.json"
---
<!-- Maintainer note. Dealer Administration D-A-47, D-A-52, D-A-53, D-A-54 (PRD Revision 1.3); KAN-914 part 2;
ADR-NEW-914-c. Last verified 2026-12-27. -->

# Commissioning: Nexotec staff work in a customer's Verwaltung (KAN-914 part 2)

- **Staff enter a dealer's data by the Betrieb's id in the path, from their own session** (D-A-52): no
  dealer token, no switch, not a support session. They reach that Betrieb's Verwaltung and nothing else of
  it — no contact, offer, stock or order. `require_tenant_match` lets staff through on a path id.
- **The module gate on Verwaltung's module routers** (`app.planning.api.resources`,
  `app.aftersales.api.service_packages`, `app.parts.api.master_data`) is
  `require_administration_entitlement(ModuleCode.X)`: for staff the modules of the Betrieb **in the path**
  decide, read at the request (404 without the module); a dealer user is judged by the token as by
  `require_entitlement`, stale-token 401 included. Never a branch inside `require_entitlement`: that one also
  stands on working routes with the Betrieb in the path (parts articles and suppliers, the planner's day), and
  Nexotec's tenant, which holds no module, keeps staff out of them. A fourth router is an ADR
  (`test_sales_routers_carry_entitlement_gate.py`, `test_kan914_staff_module_gate.py`). Labour rates ask the
  path's Betrieb themselves (`platform-labour-rates.md`).
- **The stated reason** (D-A-53): until the Betrieb is activated staff enter everything freely; in any status
  but `pending_onboarding` (never judged by `activated_at`, null on a Betrieb KAN-214's migration set active) a
  staff write that really changes legal name, UID, VAT number or liability, the VAT rate (`STAFF_REASON_FIELDS`),
  a fiscal default (`FISCAL_FIELDS`) or a bank account needs one: 422 `staff_reason_required`
  (`organisation/services/staff_reason.py`). It travels as `auditNote` on the dealership PATCH, as `reason` on the
  settings and bank-account writes (a query parameter on the DELETE) and is the audit row's `reason`. A frozen
  number range keeps its own (A-RULE-3). No other staff write asks, and a dealer user is never asked.
- **«Änderungen durch Nexotec»** (D-A-54; the matrix row `staff_changes`: the manager reads, nobody writes) is a
  read of the audit log beside `app.core.audit`'s own, never a second record: subject the Betrieb, actor **homed
  in Nexotec's tenant** (so a former employee's changes stay), a read or a support session left out
  (`administration/services/staff_change_grid.py`, a class mapped to a query, no table). So a staff write to a
  Betrieb **must** leave an audit row with the Betrieb as `tenant_id` and the values before and after; staff
  changes to a user record every field, contact details by name only (`identity/services/user.py`, KAN-201).
  A new audited entity type gets its area in `AREA_OF_ENTITY`, a new audited field its word in
  `staffChanges.json`, both held by `test_kan914_commissioning_writes.py` — which also proves each section's
  write; a `reason` counts as stated only where `STATED_REASON_ACTIONS` says a person typed it.
  On screen a field's value shows only if `staffChangeText.ts` knows how it reads: the log holds codes.
