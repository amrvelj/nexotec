---
paths:
  - "frontend/packages/ui-kit/src/datagrid/**"
  - "frontend/packages/ui-kit/src/components/KeyFigureLine*"
  - "frontend/apps/dms/src/modules/*/pages/*ListPage*"
  - "frontend/apps/dms/src/shared/grid/useGridToolbarLabels*"
  - "frontend/apps/dms/src/modules/**/*Grid.tsx"
  - "frontend/apps/dms/src/modules/vehicle/components/MappingGapsQueue*"
  - "frontend/apps/dms/src/modules/vehicle/components/catalogue/BrandsAdmin.tsx"
  - "frontend/apps/dms/src/modules/admin/components/translations/**"
  - "frontend/apps/dms/src/modules/admin/pages/ReferenceDataPage*"
  - "frontend/apps/dms/src/modules/admin/pages/StandardTextsPage*"
  - "frontend/apps/dms/src/modules/admin/pages/IntegrationPlatformView.tsx"
  - "frontend/apps/dms/src/modules/admin/pages/AccountRecoveryPage.tsx"
  - "frontend/apps/dms/src/modules/contact/components/contact-detail/useBrowserTabGrid*"
  - "frontend/apps/dms/src/modules/stock/components/stock-detail/WagenbuchTab.tsx"
  - "frontend/apps/dms/src/architecture/toolbar-knows-the-grid-selection.test.ts"
  - "frontend/apps/dms/src/architecture/every-grid-is-on-the-toolbar-line*"
---
<!-- Maintainer note. ADR-377, ADR-396, ADR-404, ADR-418. Split out of ui-grid.md (which loads beside this file)
by KAN-1601: a grid without the line does not need it. Contact 360's tabs moved onto it (KAN-1207, 2026-12-26).
Last verified against main@68c8e04 (2026-12-26). -->

# The grid's toolbar line

- **The toolbar line** (ADR-377 (1), ADR-396; kit `GridToolbar`, labels `useGridToolbarLabels`): `DataGrid`'s
  `toolbar` — view tabs with counts, search (`search`, left out where the endpoint does not search, ADR-418), «Filter» (the caller's panel), «Ansicht» (switches, row height
  Kompakt/Luftig; `ColumnChooser`), export, refresh. Every list and every grid in a record's tab is on it (KAN-1205 to
  KAN-1207; `StockListPage` the pattern): each `DataGrid` gets `toolbar`, its file drawing `GridToolbar` or a hook that does; a grid that may
  draw without it (a forwarded or conditional `toolbar`) is a ruling first, named in
  `architecture/every-grid-is-on-the-toolbar-line.test.ts` (one: Stock's deal grid, KAN-927). The old controls left the kit. `ownViews` (KAN-1284): ★, «⋯», «+ Ansicht speichern» — an own view the grid narrowed is no
  tab's (ADR-102 on the line, ADR-404); key figures: kit `KeyFigureLine`. A filter only a link sets
  (KAN-1668: one contact's orders) is a chip without an editor (`GridFilterChip.editable: false`), its ✕ alone.
- **Contact 360's four collection tabs** share `contact-detail/useBrowserTabGrid` (the line, «Alle» counting the tab, the
  heading editors); each tab draws its own `GridFilterPanel` and passes its `offeredPredicates` (the filter guard reads
  them). «Verlauf» puts the line over its cards; Stock's detail draws the deal grid without it (KAN-927).
- **A day bound in the filter editor is the kit's `DateInput`** (KAN-1692, Anto): typed as any date, or a year alone
  (`read`), or picked in its calendar, drawn in place (`calendarInPlace`: the editor sits in a popover). A popover that can
  hold it closes by a handler that leaves an inner popup's Escape alone (`useEscapeClosesPanel`), with Mantine's own `closeOnEscape` off.
- **«Ansicht» holds the whole column chooser** (ADR-377, ADR-396; no 320 px side panel), its presets «Alle», «Keine», «Standard» on every
  list (FR-UI-02, KAN-946): which columns show, never order, widths or pins; «Keine» keeps the locked ones, or the first where none is locked.
