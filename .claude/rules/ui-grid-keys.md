---
paths:
  - "frontend/packages/ui-kit/src/datagrid/**"
  - "frontend/apps/dms/src/modules/*/pages/*ListPage*"
  - "frontend/apps/dms/src/**/*Grid*.tsx"
  - "frontend/apps/dms/src/shared/grid/useRowMenuLinkLabels.ts"
  - "frontend/apps/dms/src/modules/contact/components/contact-detail/VehiclesTab*"
  - "frontend/packages/ui-kit/src/components/RowMenu*"
  - "frontend/packages/ui-kit/src/components/menuInWindow.ts"
  - "frontend/packages/ui-kit/src/theme.ts"
  - "frontend/apps/dms/src/architecture/toolbar-knows-the-grid-selection*"
  - "frontend/apps/dms/src/architecture/no-grid-inside-a-modal*"
  - "frontend/apps/dms/src/architecture/vin-columns*"
---
<!-- Maintainer note. UI/UX Specification § Keyboard and § Data grid; FR-UI-05; ADR-385. Split out of
ui-grid.md by KAN-1164/KAN-1275 (2026-12-21) to keep the full-stack sales scenario within its budget (`scripts/rule_budget.py`). Last verified against main@e3ef324 (2026-12-21). -->

# Data grids: keys, row links, cut cells and widths

Every grid's rules: `ui-grid.md`.

- **Grid keys** (KAN-1101, `datagrid/DataGridRow.tsx`): one row in the tab order (roving tabindex); ↑ ↓ move;
  Enter follows or activates the row; ⌘↵ / Ctrl+↵ opens a linked row in a new tab; Space toggles the selection,
  never opens; a cell's own control keeps its keys. Esc chain: an open popup (menu, dropdown, panel) always closes
  first, wherever the focus is (`shell/escapeOwnership.ts`); then clear the search → clear the selection → close the
  dialog. A selecting grid hands its `GridToolbar` its `selection`
  (`architecture/toolbar-knows-the-grid-selection.test.ts`). No `Modal`, `FormDialog` or `Drawer` holds a
  `DataGrid` (`architecture/no-grid-inside-a-modal.test.ts`, KAN-1145): needing one is a kit change, not an
  allow-list entry.
- **A row with a link** (`rowHref`) passes `rowMenuLinkLabels={useRowMenuLinkLabels()}` too: its row menu's navigate
  group then holds «In neuem Tab öffnen» and «Link kopieren» straight after the grid's first navigate item («Öffnen»),
  before any other (ADR-394); with none of the caller's they form the group alone (FR-UI-05, KAN-947). No test
  enforces it. A link inside an unpinned cell of such a row carries the kit's `DG_CELL_LINK_CLASS`, or the row link
  covers it in a browser (jsdom cannot tell; `e2e-layout/contactVehiclesCellLinks.layout.ts`).
- **A menu never leaves the window** (KAN-1724, ADR-497): the kit's theme gives every Mantine `Menu`, the row menu first,
  the height it has room for, and scrolling (`components/menuInWindow.ts`; `e2e-layout/menuInWindow.layout.ts`). A menu passes no
  `middlewares` and no `overflow` of its own, and nothing drawn outside its box (an arrow, a submenu) shows.
- **A cut cell ends in «…» and names its full text on hover** (`datagrid/cellTitle.ts`); `meta.fitChars` starts an
  unsized column N characters wide, every VIN column `VIN_LENGTH` (`architecture/vin-columns-fit-a-vin.test.ts`,
  KAN-1178). A width comes from the content, never a guessed pixel count (KAN-1651, ADR-504): a sized column
  names `columnWidthForChars(DATE_LENGTH)`, a badge's `columnWidthForBadge(<every label in the UI language>)`; automatic
  columns are weighed by it, so what a list is read for stays whole and a lower rank leaves (`e2e-layout/inFull.ts` proves it).
  The kit widens a sized column to its heading, sort sign included (KAN-1833, `datagrid/headingWidth.ts`).
- **On Linux (a session, GitHub) the layout lane draws without the font «Inter»** (`e2e-layout/fonts.conf`, KAN-1833): the app
  names it and does not ship it, so GitHub's machine draws Liberation Sans, and a width tuned on a machine with Inter was cut
  there. `LAYOUT_FONTS=installed npm run test:layout` uses the machine's own fonts. On a Mac the browser cannot hide a font:
  there the lane measures with Inter where it is installed, so a width is proved on Linux.
- Column minimums and an unsized left-pinned column's width are CSS custom properties on the table
  (`--dg-col-min-<id>`, `--dg-col-w-<id>`), written by the header as it measures, never React state (ADR-385,
  KAN-1158).
- **A column without a width starts from its content** (KAN-946, ADR-480; `datagrid/useContentWidths.ts`): never narrower than its
  heading or its widest value on screen, up to 240 px (then the grid scrolls sideways); only the spare width is shared. Measured when
  rows arrive, never on a scroll; it only grows. A name column on a main list still names its `width` with `grow`.
