---
paths:
  - "frontend/packages/ui-kit/src/datagrid/filterPredicate*"
  - "frontend/packages/ui-kit/src/datagrid/filterRowsInBrowser*"
  - "frontend/apps/dms/src/modules/parts/partsOptions.ts"
  - "frontend/apps/dms/src/modules/parts/pages/SuppliersListPage*"
  - "frontend/apps/dms/src/modules/parts/pages/WithoutOrderListPage*"
  - "frontend/apps/dms/src/modules/contact/contactOptions.ts"
  - "frontend/apps/dms/src/modules/admin/pages/LocationsListPage*"
  - "frontend/apps/dms/src/modules/admin/components/locations/**"
  - "frontend/apps/dms/src/modules/admin/pages/ReferenceDataPage*"
  - "frontend/apps/dms/src/modules/admin/referenceData*"
  - "frontend/apps/dms/src/modules/vehicle/components/MappingGapsQueue*"
  - "frontend/apps/dms/src/modules/vehicle/components/mappingGapFilters*"
  - "frontend/apps/dms/src/modules/vehicle/components/catalogue/BrandsAdmin*"
  - "frontend/apps/dms/src/modules/vehicle/components/catalogue/brandFilters*"
  - "frontend/apps/dms/src/modules/admin/components/dataExport/**"
  - "frontend/apps/dms/src/modules/admin/components/recovery/recoveryFilters*"
  - "frontend/apps/dms/src/modules/admin/pages/AccountRecoveryPage*"
  - "frontend/apps/dms/src/modules/admin/components/supportSessions/staffFilters*"
  - "frontend/apps/dms/src/modules/admin/pages/PlatformUsersPage*"
  - "frontend/apps/dms/src/modules/stock/components/stock-detail/wagenbuchFilters*"
  - "frontend/apps/dms/src/modules/admin/pages/StandardTextsPage*"
  - "frontend/apps/dms/src/modules/admin/components/standardTexts/**"
  - "frontend/apps/dms/src/modules/admin/components/translations/**"
  - "frontend/apps/dms/src/architecture/grid-filters-are-applied.test.ts"
---

# Grid filters applied in the browser

Split from `ui-grid-filters.md` (the rule budget); the rest of filtering, views and URL state is there.

- **A short list read whole filters where it sorts, in the browser** (ADR-338, KAN-1070; T14 «Lieferanten»): its
  fields name their conditions, the kit's `filterRowsInBrowser` applies them (text as the browser sort compares, a row
  without a value kept only by an exclusion, a date only «ab» / «bis» a calendar day — `onOrAfter` / `onOrBefore`,
  inclusive, the grid's `valueOf` handing the day its cell shows in Europe/Zurich, a row without a date failing both
  (ADR-389, KAN-1106) — and any other date condition refused), and its filter function is registered in
  `BROWSER_FILTERS` of `grid-filters-are-applied.test.ts`, which runs every offered field × condition through it.
- **A paged list that sorts in the browser over every page filters there too** (ADR-430; the UI strings and the mapping-gap queue, KAN-1207): while
  a filter is set the remaining pages load, as for a sort, and its browser filter narrows the whole result, the authority
  for every field; what the endpoint narrows exactly (the area; «bearbeitet» only without a search, which it asks of the same row) is sent too, so it pages less. Registered as a
  browser filter, as above.
- **A list read in one capped page** (the latest reports first, no cursor — the missing-key log, KAN-709) sorts and filters
  that page in the browser, as above, and says so whenever the page is full (`translations.missing.latestOnly`): an
  empty filtered result then holds for the page shown, not the whole log.
