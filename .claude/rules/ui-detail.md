---
paths:
  - "frontend/packages/ui-kit/src/detail/**"
  - "frontend/packages/ui-kit/src/shell/Overlay*"
  - "frontend/packages/ui-kit/src/shell/overlayStack*"
  - "frontend/packages/ui-kit/src/shell/escapeOwnership.ts"
  - "frontend/packages/ui-kit/src/shell/BreadcrumbContext.tsx"
  - "frontend/packages/ui-kit/src/components/RowMenu*"
  - "frontend/packages/ui-kit/src/components/DocumentPreview.tsx"
  - "frontend/apps/dms/src/modules/*/pages/*DetailPage*"
  - "frontend/apps/dms/src/modules/*/pages/*CreatePage*"
  - "frontend/apps/dms/src/test/screens/Detail*"
  - "frontend/apps/dms/src/modules/sales/pages/OfferWorkspace*"
  - "frontend/apps/dms/src/**/*owMenu*"
  - "frontend/apps/dms/src/modules/*/components/*-detail/**"
  - "frontend/apps/dms/src/modules/sales/components/deal-workspace/**"
  - "frontend/apps/dms/src/modules/sales/components/OfferGenerateReviewModal*"
  - "frontend/apps/dms/src/architecture/detail-header*"
---
<!-- Maintainer note. ADR-059, ADR-061 (as amended 2026-10-30), ADR-063, ADR-104; FR-UI-07
(breadcrumb). Split out of ui.md by KAN-615 (2026-11-13). Last verified against main@e3ef324 (2026-12-21). -->

# Detail screens, overlays and actions

- **ADR-061** — every detail screen: **one primary action, one alternative, and an overflow
  carrying the entity's full row menu** — same items, same order, same disabled-with-explanation entries. The row menu is the single
  definition of what can be done to an entity; list and detail both render from it. **Edit is no
  primary anywhere** (fields edit inline), and no primary only selects a tab
  (`src/architecture/detail-header-primary-is-not-a-tab-switch.test.ts`). Disabled-with-explanation
  is for the entity's **state**; an action the role may not write is **hidden** (ADR-104,
  `platform-permissions.md`) and its inline field plain text, never disabled with a reason; a deal container takes that as
  `canWrite`, the state as `readOnly`; a `RowMenu` with no entry draws nothing (KAN-1649).
- A fact that belongs to the record's head and is no badge is `DetailHeader`'s `line`, one line under the badges (KAN-1668).
- **ADR-059** — opening a record from inside a process renders it as an **overlay**, not a
  navigation; losing a half-built offer is a defect. The naive version (set the hash, set it
  back) fires the router and destroys the screen underneath — the bug the kit's overlay prevents.
- **ADR-063** — generating an offer is **two steps**: build, then review the rendered document in
  the contact's correspondence language with the seller-only margin panel *beside* it, never on
  it.
- **Breadcrumb:** a page's segment that names a screen is a `{ label, href }`
  (`BreadcrumbSegment`) and renders as a link — the list segment on every entity detail, the
  create screens, the offer workspace, a location's detail; a nav group or a section without a
  screen of its own (Stammdaten, Verwaltung and its menus, Mein Konto) and the current screen stay text. The
  root is the dashboard (`ui-shell.md`).
