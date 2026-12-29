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
  - "app/valuation/api/deduction_presets_admin.py"
  - "tests/cross_context/test_kan914_*.py"
  - "tests/platform/test_kan914_*.py"
  - "tests/cross_context/test_kan1705_staff_read_no_agreement_contact.py"
  - "tests/cross_context/test_kan1711_staff_reach_no_work_of_a_betrieb.py"
  - "tests/staff_gate_walk.py"
  - "frontend/apps/dms/src/modules/admin/components/business/**"
  - "frontend/apps/dms/src/modules/admin/components/dealerships/**"
  - "frontend/apps/dms/src/modules/admin/components/staffChanges/**"
  - "frontend/apps/dms/src/modules/admin/pages/AllDealershipsPage*"
  - "frontend/apps/dms/src/shared/commissioning/**"
  - "frontend/apps/dms/src/shared/useAdministeredDealership*"
  - "frontend/apps/dms/src/i18n/locales/*/staffChanges.json"
  - "frontend/apps/dms/src/shared/dealershipQueryKeys.ts"
---
<!-- Maintainer note. Dealer Administration D-A-47, D-A-52, D-A-53, D-A-54 (PRD Revision 1.3); KAN-914 part 2;
ADR-472, ADR-473; KAN-1705, KAN-1706, KAN-1711, ADR-496. Last verified 2026-12-27. -->

# Commissioning: Nexotec staff work in a customer's Verwaltung (KAN-914 part 2)

- **Staff enter a dealer's data by the Betrieb's id in the path, from their own session** (D-A-52): no
  dealer token, no switch, not a support session. They reach that Betrieb's Verwaltung and nothing else of
  it — no contact, offer, stock or order; of its part master the names the service catalogue's picker offers
  (`…/aftersales/service-packages/articles`). `require_tenant_match` lets staff through on a path id.
- **The module gate on Verwaltung's module routers** (`app.planning.api.resources`,
  `app.aftersales.api.service_packages`, `app.parts.api.master_data`, `app.valuation.api.deduction_presets_admin`) is
  `require_administration_entitlement(ModuleCode.X)`: for staff the modules of the Betrieb **in the path**
  decide, read at the request (404 without the module); a dealer user is judged by the token as by
  `require_entitlement`, stale-token 401 included. Never opened inside `require_entitlement`: that one also
  stands on working routes with the Betrieb in the path (parts articles and suppliers, the planner's day).
  A fifth router is an ADR (the fourth: ADR-526)
  (`test_sales_routers_carry_entitlement_gate.py`, `test_kan914_staff_module_gate.py`). Labour rates ask the
  path's Betrieb themselves (`platform-labour-rates.md`).
- **A Betrieb's work is shut to staff by the working gate** (KAN-1711, ADR-496), for it names the Betrieb's
  customers and suppliers. Where the path names the Betrieb, `require_entitlement` and `require_any_entitlement` answer a
  `platform_admin` 404 outside a support session, whatever modules the token carries (a staff account still homed in a
  Betrieb carries that Betrieb's). `reaches_work_of` (`app/core/permissions.py`) is the one statement of who may: in a
  support session, that Betrieb only. A Verwaltung answer that names a contact asks the same function and leaves name
  and id null (the agreed labour rates). A new route needs no entry: `test_kan1705_dealership_reads_name_no_contact_for_staff.py`
  reads the gate off it and fails on a contact in any answer staff can reach.
- **The stated reason** (D-A-53): until the Betrieb is activated staff enter everything freely; in any status
  but `pending_onboarding` (never judged by `activated_at`, null on a Betrieb KAN-214's migration set active) a
  staff write that really changes legal name, UID, VAT number or liability, the VAT rate (`STAFF_REASON_FIELDS`),
  a fiscal default (`FISCAL_FIELDS`), a bank account or the account a location's invoices name needs one: 422 `staff_reason_required`
  (`organisation/services/staff_reason.py`). It travels as `auditNote` on the dealership PATCH, as `reason` on the
  settings, bank-account and location writes (a query parameter on the DELETE) and is the audit row's `reason`. A frozen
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
- **The Betrieb a Nexotec employee has open is the screen's state** (ADR-473; `shared/commissioning/`): chosen
  with «Verwaltung öffnen» on Nexotec › Betriebe › Alle Betriebe, kept in `sessionStorage` with the user it belongs
  to, ended by «Beenden», the sign-out or another user. No token, no `switch-dealership`, no support session. A change
  of it empties the query cache first (`auth/holderOfTheCache.ts`): few query keys name their Betrieb.
  `useAdministeredDealership` alone hands it to the Verwaltung screens, with that Betrieb's modules and status;
  `CommissioningGate` holds the screens back until both are read. While one is open the sidebar offers its Verwaltung
  and «Nexotec» only, ⌘K finds screens and no records, «+ Neu» and the breadcrumb's dashboard are away, and the banner
  stands in the one notice slot, below a support session's, above the deployment notice.
- **Any other address is refused while one is open** (KAN-1706, ADR-513; `CommissioningBounds.tsx`, in both shells): the page
  says why, with «Beenden», which opens that same address (the banner's too, there), and the way back to the Verwaltung. Beside the Verwaltung only
  «Nexotec», the person's own pages (`/account…`, the inbox), `/status` and the provider callbacks stay open. A new route
  is refused until it is named in `addressesWhileOpen.ts`; `CommissioningBounds.routes.render.test.tsx` walks the route table of `App.tsx`.
- **What is the Betriebs-Admin's own is not offered to staff** (`byStaff`): confirming number ranges, accepting the
  legal texts and activating, copying from a sister, fixed rates agreed with a contact. `needsReason` says when a
  section of Firmendaten or of a location asks for the stated reason (`StaffReasonField`).
