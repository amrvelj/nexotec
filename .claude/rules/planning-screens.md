---
paths:
  - "app/planning/api/**"
  - "frontend/apps/dms/src/modules/admin/pages/PlannerResourcesPage*"
  - "frontend/apps/dms/src/modules/admin/components/plannerResources/**"
  - "frontend/apps/dms/src/modules/planning/**"
  - "frontend/packages/ui-kit/src/planner/**"
---
<!-- Maintainer note. Split out of planning.md by KAN-1044 (drift audit 2026-12-07, the byte budget): the S7
screen (KAN-808 PR-2) and the planner page (KAN-809; ADR-231). The context's rules stay in planning.md.
Last verified against main@e3ef324 (2026-12-21). -->

# Planning's screens: S7 resources and the planner page

- **Built (KAN-808 PR-2): the S7 screen** `/administration/workshop/planner-resources` (`PlannerResourcesPage`,
  `modules/admin/components/plannerResources/`; a «Werkstatt» tab since KAN-963, shown with `aftersales`, capability `planner_resources` — read-only
  without the write). It shows O6 and O7 in one read-only line — they are set on Erweitert › Grundwerte (D-A-48,
  `platform-settings.md`) —, then
  the three lists — a name in the UI language from `nameTranslations`, else `name`; a sample badge with «Bestätigen», and «Alle bestätigen» on a list with two or more (KAN-1639, ADR-535: `POST …/confirmations`, one version per row in the body, a stale or gone row refused alone);
  delete offered disabled while a resource uses the entry — and the resources per location (filter): a person added
  from `/person-candidates` with the kit's `Picker`, a workplace by name; type, qualifications, sort order, deactivate
  (a confirm that says its bookings are marked) and reactivate; `personActsHere: false` marked «Arbeitet nicht mehr
  hier»; the working week read-only for everybody, with the day the next hours start and a link to the user's «Arbeitszeit» tab for who may open Verwaltung (worktime's: `planning-hours.md`). Every versioned write sends
  If-Match; a refusal shows through `apiRefusalText`, a stale 409 with «Neu laden». The booking UI is the planner page (below).
- **Built (KAN-809; ADR-231): the planner page** `/planner` (`modules/planning`, sidebar «Planer» with
  `aftersales`), PL1: one Europe/Zurich day of one location (both in the URL), a row per person and per
  workplace in the kit's `ResourceDayGrid`, a person hatched outside their hours of that date (the answer's `people`: `planning-hours.md`), «neu einplanen» in words. API
  `api/bookings.py` (`aftersales` gate, then the Workshop read gate, ADR-348), matrix row `planner` (ruling 180: aftersales and the manager read and write):
  `GET …/planning/day` (bookings not released holding a resource of the location, overlapping the day;
  O6 or null), `PATCH …/bookings/{id}` (move, If-Match, `confirmedWarnings`), `POST …/bookings/{id}/release`,
  `POST …/blocks`. PL2 changes and releases only — work and slots are booked from the order (KAN-812;
  Anto, 2026-11-26); a warning is overruled by re-sending exactly the warnings shown, and the dialog says
  it is recorded. PL4: people and/or workplaces, from, to, an optional note (no car, no weekly repeat).
  Times are Zurich's whatever the browser's zone (`plannerTime.ts`).
