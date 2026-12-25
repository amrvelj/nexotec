---
paths:
  - "frontend/packages/ui-kit/src/datagrid/**"
  - "frontend/apps/dms/src/pages/*ListPage*"
  - "frontend/apps/dms/src/modules/*/pages/*ListPage*"
  - "frontend/apps/dms/src/pages/listGrids*"
  - "frontend/apps/dms/src/pages/listRowActions*"
  - "frontend/apps/dms/src/modules/stock/components/GroupStockGrid*"
  - "frontend/apps/dms/src/**/*Grid*"
  - "frontend/apps/dms/src/*Options.ts"
  - "frontend/apps/dms/src/modules/*/*Options.ts"
  - "frontend/apps/dms/src/hooks/useDataGridLabels.ts"
  - "frontend/apps/dms/src/hooks/useColumnPanelLabels.ts"
  - "frontend/apps/dms/src/hooks/useGridToolbarLabels*"
  - "frontend/apps/dms/src/hooks/useGridPreferences.ts"
  - "frontend/apps/dms/src/hooks/*ersistedPreference*"
  - "frontend/apps/dms/src/utils/gridExport*"
  - "frontend/apps/dms/src/utils/columnRegistry*"
  - "frontend/apps/dms/src/hooks/useSortInUrl*"
  - "frontend/apps/dms/src/pages/StandardTextsPage*"
  - "frontend/apps/dms/src/pages/ReferenceDataPage*"
  - "frontend/apps/dms/src/pages/AccountRecoveryPage.tsx"
  - "frontend/apps/dms/src/pages/IntegrationPlatformView.tsx"
  - "frontend/apps/dms/src/components/translations/UiStringsPanel*"
  - "frontend/apps/dms/src/components/translations/MissingTranslationsCard*"
  - "frontend/apps/dms/src/components/translations/StandardTextSeedsPanel*"
  - "frontend/apps/dms/src/architecture/grid-*"
  - "frontend/apps/dms/src/modules/vehicle/components/MappingGapsQueue*"
  - "frontend/apps/dms/src/modules/vehicle/components/catalogue/BrandsAdmin.tsx"
  - "frontend/apps/dms/src/modules/contact/components/contact-detail/ExternalIdsTab.tsx"
  - "frontend/apps/dms/src/modules/contact/components/contact-detail/VehiclesTab*"
  - "frontend/apps/dms/src/modules/contact/components/contact-detail/OffersContractsTab.tsx"
  - "frontend/apps/dms/src/modules/contact/components/contact-detail/offersContracts*"
  - "frontend/apps/dms/src/modules/stock/components/stock-detail/WagenbuchTab.tsx"
---
<!-- Maintainer note. ADR-060, ADR-092; UI/UX Core Principles (grids).
Split out of ui.md by KAN-615 (2026-11-13); filters, views and URL state split out to
ui-grid-filters.md by KAN-743 (2026-11-17), so a plain grid (a Contact 360 tab) loads only this.
Last verified against main@e3ef324 (2026-12-21). -->

# Data grids

Filters, saved views, URL state and the list-query layer: `ui-grid-filters.md` (in the browser: `ui-grid-browser-filters.md`); keys, row links, cut cells and widths: `ui-grid-keys.md`.

- **Every grid** (UI/UX Core Principles): every column sortable server-side (the short administration lists, a Betrieb's suppliers (T14) and purchases without an order (T11), Standorte, the Wagenbuch and Contact 360's tabs, each read whole, sort in the browser: kit `sortRowsInBrowser`, sort in the URL via `useSortInUrl`; ADR-158, KAN-516); column order,
  visibility, width and pinning configurable and persisted per user; a three-dots row menu on every
  row; cursor-based lazy loading; maximum density; Shift + wheel scrolls horizontally.
- **ADR-060** — every persisted field is available as a column; a documented subset is visible by
  default; a stored field that cannot be put on screen is a defect. A grid with a Columns panel
  passes `gridPrefs.columnLayout ?? defaultColumnLayout(columnRegistry)` to both `DataGrid` and the
  panel (`src/architecture/grid-default-column-layout.test.ts` accepts only a `const` bound to that
  expression); `DataGrid` stays layout-agnostic: given no layout, as on a grid without a panel, it
  renders every column (ADR-092).
- **The toolbar line** (ADR-377 (1), ADR-396; kit `GridToolbar`, labels `useGridToolbarLabels`): `DataGrid`'s
  `toolbar` — view tabs with counts, search (`search`, left out where the endpoint does not search, ADR-418), «Filter» (the caller's panel), «Ansicht» (switches, row height
  Kompakt/Luftig; `ColumnChooser`), export, refresh. Stock, Contacts, Sales, Valuations, the workshop orders, the parts lists (articles, suppliers, without an order), the vehicle register, Verwaltung › Benutzer, Providers › connections, the support-session log, Standorte, the reference data, the standard texts, the UI strings, the text templates and the missing-key log are on it (KAN-1205, KAN-1206, KAN-1207; `StockListPage` the pattern), the
  other lists move in UIR-04 (KAN-1207); `ownViews` (KAN-1284): ★, «⋯», «+ Ansicht speichern» — an own view the grid narrowed is no
  tab's (ADR-102 on the line, ADR-404); key figures: kit `KeyFigureLine`.
- **Rows** (ADR-377 (6), (7)): one line, two heights (`comfortable` draws as `default`); `meta.grow` shares
  the spare width; `meta.auto` (rank) shows as the width allows, the user's on/off on top (`hidden`; `shown` pins one on, Anto); «Ansicht» shows one the width leaves out unticked, «passt nicht» (KAN-1305); sums: `totals`.
  Calm rows: only the selection tints a row; attention is words in the warning colour (KAN-1304).
- Group stock is a scope switch, not a second grid with columns removed (`inventory.md`).
