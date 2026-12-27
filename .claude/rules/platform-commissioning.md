---
paths:
  - "app/platform/organisation/services/entitlement.py"
  - "app/planning/api/resources.py"
  - "app/aftersales/api/service_packages.py"
  - "app/parts/api/master_data.py"
  - "tests/cross_context/test_kan914_*.py"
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
