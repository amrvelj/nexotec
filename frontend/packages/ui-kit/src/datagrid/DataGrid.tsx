import { AutoLeftOutContext } from "./autoLeftOut";
import { useCallback, useEffect, useMemo, useRef, type CSSProperties, type ReactNode } from "react";
import { flexRender, getCoreRowModel, useReactTable } from "@tanstack/react-table";
import { useVirtualizer } from "@tanstack/react-virtual";
import { CircleAlert } from "lucide-react";
import { purple, radius, semantic, slate, slate25, spacing, white } from "../tokens";
import { RowMenu, type RowMenuGroups, type RowMenuLinkLabels } from "../components/RowMenu";
import { formatNumber } from "../format/swissNumber";
import { HeaderCell, HeadingFiltersContext, type HeadingFilters } from "./DataGridHeader";
import { GridCellContext } from "./cellContainment";
import { CELL_FONT_SIZE, columnWidthForChars } from "./charWidth";
import { withWholeHeadings } from "./headingWidth";
import { columnIdOf, fitAutoColumns, registryFromColumns, resizeColumn, resolveColumnLayout, type ColumnLayoutState } from "./columnLayout";
import { EmptyState, SkeletonRow, SKELETON_ROWS } from "./DataGridPlaceholders";
import "./datagrid.css";
import { Row, useRowKeys, type LinkLike } from "./DataGridRow";
import { SELECTION_COLUMN_WIDTH, SelectCell, SelectHeaderCell, SelectRowCheckbox } from "./DataGridSelection";
import { contentBasis, contentMinWidth, FIT_ATTRIBUTE, useContentWidths } from "./useContentWidths";
import { useAvailableWidth, useHiddenSides } from "./useHiddenSides";
import { CELL_TEXT_ATTRIBUTE, showCutCellText } from "./cellTitle";
import { columnFlex, ROW_HEIGHT, drawnDensity, type Density, type EmptyStateConfig, type GridColumnDef, type SortSpec } from "./types";
import { escapeBelongsToAPopupInside } from "../shell/escapeOwnership";


const ACTION_COLUMN_WIDTH = 48;
/** The narrowest an unsized column gets — unless its heading needs more. */
const UNSIZED_MIN_WIDTH = 120;
/** …or its `meta.fitChars`: what React knows of an unsized column's width before its heading and its
 * content are measured. */
const unsizedFloor = (meta: { fitChars?: number; mono?: boolean } | undefined) =>
  Math.max(UNSIZED_MIN_WIDTH, meta?.fitChars ? columnWidthForChars(meta.fitChars, { mono: meta.mono }) : 0);

export type { HeadingFilters } from "./DataGridHeader";

/** KAN-1158 — a column's measured minimum (its heading's width) and an unsized
 * left-pinned column's rendered width live in CSS custom properties on the
 * table, written by its header when it measures: a measurement re-lays the
 * grid out but never re-renders it. The column id is escaped injectively
 * (every character but a letter, digit or «-» as `_<code point>_`), since an
 * id need not be a CSS identifier. */
const cssName = (columnId: string) => columnId.replace(/[^A-Za-z0-9-]/g, (c) => `_${c.codePointAt(0)}_`);
const minWidthVar = (columnId: string) => `--dg-col-min-${cssName(columnId)}`;
const renderedWidthVar = (columnId: string) => `--dg-col-w-${cssName(columnId)}`;
/** A sum of pixel lengths, some of them `var(…)`s: a number while all are numbers. */
function sumLengths(terms: (number | string)[]): number | string {
  const pixels = terms.reduce<number>((sum, term) => (typeof term === "number" ? sum + term : sum), 0);
  const variables = terms.filter((term): term is string => typeof term === "string");
  if (variables.length === 0) return pixels;
  return `calc(${[...(pixels ? [`${pixels}px`] : []), ...variables].join(" + ")})`;
}

const NO_WRAP_ELLIPSIS: CSSProperties = { overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" };

/** § Composite cells, `default` density, one line: the primary keeps its
 * content width (capped at the cell) and does not shrink (KAN-573). */
const INLINE_COMPOSITE_PRIMARY_STYLE: CSSProperties = {
  ...NO_WRAP_ELLIPSIS,
  fontSize: 14,
  color: slate[9],
  flex: "0 0 auto",
  maxWidth: "100%",
};

/** The clipping box reaches 4 px into the cell's padding (and gives it
 * back), so a focus ring (`--focus-ring`, 3.5 px) on a link inside is not
 * clipped by it; the text and the «…» stay where they were. */
const CELL_TEXT_FOCUS_ROOM: CSSProperties = { padding: 4, margin: -4 };
/** KAN-1178 — a plain cell's line. The ellipsis is drawn by the box whose
 * own inline content overflows: set only on the cell, around this block, it
 * never showed, and the text was cut mid-character. */
const PLAIN_CELL_PRIMARY_STYLE: CSSProperties = { ...NO_WRAP_ELLIPSIS, ...CELL_TEXT_FOCUS_ROOM, fontSize: CELL_FONT_SIZE, color: slate[9] };

/** …and the secondary takes what is left, shrinking to an ellipsis (to
 * zero width if need be) before the primary gives up anything. */
const INLINE_COMPOSITE_SECONDARY_STYLE: CSSProperties = {
  ...NO_WRAP_ELLIPSIS,
  fontSize: 12,
  color: slate[5],
  flex: "0 1 auto",
  minWidth: 0,
};

export interface DataGridSelectionProps<T = unknown> {
  selectedIds: Set<string>;
  onSelectionChange: (selectedIds: Set<string>) => void;
  /** KAN-291 — the selection header checkbox's accessible name. With the
   * selection, so a grid that selects cannot omit it (KAN-422). */
  selectAllLabel: string;
  /** KAN-313 — each row's selection checkbox's accessible name, built
   * from the row so it names the record ("Zeile auswählen: Müller
   * Hans"). Never the row menu's name: two controls on one row must not
   * share one. */
  selectRowLabel: (row: T) => string;
}

/** The strings this generic grid owns itself (footer count, retry,
 * loading-more, row-actions trigger), all translated by the caller: the
 * kit ships no English of its own (KAN-422). */
export interface DataGridLabels {
  showing: (shown: number) => string;
  showingOfTotal: (shown: number, total: string) => string;
  /** Shown while a page loads — the first one (in the footer, KAN-917) or a further one. */
  loadingMore: string;
  retry: string;
  rowActionsLabel: string;
  /** The footer's sort, after the count (the drawing: «30 Fahrzeuge, sortiert nach Standtage ▼»;
   * ADR-377): given the sorted column's name and its direction. Omitted: the count alone. */
  sortedBy?: (column: string, direction: "asc" | "desc") => string;
}

export interface DataGridProps<T> {
  columns: GridColumnDef<T>[];
  rows: T[];
  getRowId: (row: T) => string;
  sort: SortSpec[];
  onSortChange: (sort: SortSpec[]) => void;
  /** KAN-461: the fields the endpoint sorts (its grid schema): a header sorts exactly when its id is in
   * the set. Omitted, `meta.sortField` decides (a grid not on the list-query layer). */
  sortableFields?: ReadonlySet<string>;
  density: Density;
  rowHref?: (row: T) => string;
  linkComponent?: LinkLike;
  loading: boolean;
  /** A background refetch of the CURRENT page (a filter/sort change, a
   * manual refresh) — distinct from `loading` (nothing shown yet) and
   * `fetchingNextPage` (loading a page beyond what's already shown).
   * Renders as a 2px indeterminate line under the header, never a full
   * skeleton replacing rows the user can already see. */
  refetching?: boolean;
  fetchingNextPage: boolean;
  hasNextPage: boolean;
  onLoadMore: () => void;
  error?: string | null;
  onRetry?: () => void;
  total: number | null;
  totalIsEstimate: boolean;
  isFiltered: boolean;
  emptyState: EmptyStateConfig;
  emptyFilteredState?: EmptyStateConfig;
  /** § ADR-061 — returns the row's actions grouped per the fixed contract
   * (Navigate/Edit/Create-from/Export-print/Destructive), never raw JSX;
   * `RowMenu` is what actually renders them, so the grid and a detail
   * screen's overflow render from the identical definition. */
  rowActions?: (row: T) => RowMenuGroups;
  /** § FR-UI-05 (KAN-947) — given with `rowHref` and `rowActions`, every row menu's navigate group
   * gains «In neuem Tab öffnen» and «Link kopieren» for the row's `rowHref`, straight after the
   * grid's own first navigate item («Öffnen»; `RowMenu`). A grid adopts
   * them by passing the labels (`useRowMenuLinkLabels`). */
  rowMenuLinkLabels?: RowMenuLinkLabels;
  /** Activate a row by click or Enter — distinct from `rowHref`
   * (navigates) and `selection` (bulk). For a grid whose rows are *picked*
   * rather than opened: the configurator's "Find the car" browse (C-C).
   * A cell's own interactive control still wins — cells `stopPropagation`. */
  onRowActivate?: (row: T) => void;
  /** Omit for a grid with no bulk actions. When present, a checkbox column
   * is pinned to the left of every other column, selection is against
   * `getRowId`, and the header checkbox toggles every currently *loaded*
   * row (not just the on-screen virtual window) — "select all N matching"
   * across pages the grid hasn't fetched yet is SelectionBar's own concern
   * (§ Action Bar — selection replaces the chip row), not this component's. */
  selection?: DataGridSelectionProps<T>;
  /** § Columns (ADR-060) — the user's own show/hide/reorder/resize/pin
   * state, from the toolbar's column chooser (`ColumnChooser` in «Ansicht»). Omit for a grid that renders its
   * `columns` prop exactly as given, with no user layout control at all —
   * the two are fully independent; the fixed-order columns of a grid that
   * hasn't adopted this yet are completely unaffected. */
  columnLayout?: ColumnLayoutState;
  onColumnLayoutChange?: (layout: ColumnLayoutState) => void;
  /** The list's toolbar line (`GridToolbar`; ADR-377 (1), KAN-1204), drawn first on the grid's
   * own card, above the headings. Omit on a grid that has none. */
  toolbar?: ReactNode;
  /** A list with sums (ADR-377 (7)): the totals row under the rows — its accessible name
   * («Summen», the caller's) and each column's figure by column id («30 Fzg.», «Ø 51», a sum),
   * formatted by the caller. Omit on a list without sums. */
  totals?: { label: string; cells: Record<string, ReactNode> };
  /** Each filterable heading's sign, opening the one filter editor for its column. Omit on a grid
   * without filters. */
  headingFilters?: HeadingFilters;
  labels: DataGridLabels;
  /** The grid's accessible name (its `role="table"`), in the UI language —
   * for a screen that holds more than one list, or names its list (a
   * category tab's label). Omit where the page's heading names the grid. */
  ariaLabel?: string;
}

/**
 * § Overviews — The Data Grid. "The single most important pattern in the
 * DMS." TanStack Table (headless, column model) + TanStack Virtual
 * (windowed rendering) rendered entirely with our own Mantine/token-based
 * markup, per the doc's stack decision.
 */
export function DataGrid<T>({
  columns: givenColumns,
  rows,
  getRowId,
  sort,
  onSortChange,
  sortableFields,
  density,
  rowHref,
  linkComponent,
  loading,
  refetching,
  fetchingNextPage,
  hasNextPage,
  onLoadMore,
  error,
  onRetry,
  total,
  totalIsEstimate,
  isFiltered,
  emptyState,
  emptyFilteredState,
  rowActions,
  rowMenuLinkLabels,
  onRowActivate,
  selection,
  columnLayout,
  onColumnLayoutChange,
  toolbar,
  totals,
  headingFilters,
  labels,
  ariaLabel,
}: DataGridProps<T>) {
  const L = labels;
  const Link = linkComponent;
  const scrollRef = useRef<HTMLDivElement>(null);
  // KAN-940 — which sides hide scrolled-out columns (useHiddenSides.ts).
  const { hiddenSides, measureHiddenSides } = useHiddenSides(scrollRef);
  const availableWidth = useAvailableWidth(scrollRef, Boolean(columnLayout) && givenColumns.some((c) => c.meta?.auto !== undefined));
  // Two heights, one line at both (ADR-377 (6)).
  const rowHeight = ROW_HEIGHT[drawnDensity(density)];

  // KAN-1833 — before anything weighs or offsets a width: a sized column is as wide as its heading needs.
  const filterColumnIds = headingFilters?.columnIds;
  const columns = useMemo(
    () =>
      withWholeHeadings(givenColumns, {
        sortable: (c) => (sortableFields ? sortableFields.has(columnIdOf(c)) : c.meta?.sortField !== undefined),
        filterable: (id) => filterColumnIds?.has(id) ?? false,
      }),
    [givenColumns, sortableFields, filterColumnIds],
  );

  // § Columns (ADR-060) — reorder/hide/resize/pin only ever applies on top
  // of the caller's own `columns`; a grid with no `columnLayout` renders
  // them exactly as given, unchanged from before this existed.
  let orderedColumns: GridColumnDef<T>[] = columns;
  if (columnLayout) {
    const registry = registryFromColumns(columns);
    const resolved = resolveColumnLayout(registry, columnLayout);
    const byId = new Map(columns.map((c) => [String(c.id ?? ("accessorKey" in c ? c.accessorKey : "")), c]));
    orderedColumns = resolved.visibleOrder
      .map((id) => byId.get(id))
      .filter((c): c is GridColumnDef<T> => Boolean(c))
      .map((c) => {
        const id = String(c.id ?? ("accessorKey" in c ? c.accessorKey : ""));
        const widthOverride = resolved.widths[id];
        const pinnedOverride = resolved.pinnedLeftIds.has(id) ? ("left" as const) : c.meta?.pinned;
        if (widthOverride === undefined && pinnedOverride === c.meta?.pinned) return c;
        return { ...c, meta: { ...c.meta, width: widthOverride ?? c.meta?.width, pinned: pinnedOverride } };
      });
  }

  // ADR-377 (6): the automatic columns join by rank while they fit the grid's width; the frozen
  // and fixed ones are always drawn, the user's own on/off is already applied above.
  // Only on a grid with a column layout: there the user can switch a column back on (ADR-060);
  // a grid without one draws every column (ADR-092).
  const autoLeftOut = !columnLayout ? new Set<string>() : fitAutoColumns(
    [
      // An automatic column the user switched on is drawn whatever the width (Anto, 22.12.2026).
      ...orderedColumns.map((c) => ({
        id: columnIdOf(c),
        // KAN-1651: an unsized column weighs what its `fitChars` keeps free, not the bare 120 px: weighed
        // too light, a later column joined and pushed the ones the list is read for out of sight.
        width: c.meta?.width ?? unsizedFloor(c.meta),
        auto: columnLayout?.shown?.includes(columnIdOf(c)) ? undefined : c.meta?.auto,
      })),
      ...(selection ? [{ id: "__select", width: SELECTION_COLUMN_WIDTH }] : []),
      ...(rowActions ? [{ id: "__actions", width: ACTION_COLUMN_WIDTH }] : []),
    ],
    availableWidth,
  );
  if (autoLeftOut.size > 0) orderedColumns = orderedColumns.filter((c) => !autoLeftOut.has(columnIdOf(c)));
  // KAN-1305: the toolbar's «Ansicht» learns which ones; one value per set of ids, not per render.
  const autoLeftOutKey = [...autoLeftOut].sort().join("\n");
  const autoLeftOutValue = useMemo<ReadonlySet<string>>(
    () => new Set(autoLeftOutKey ? autoLeftOutKey.split("\n") : []),
    [autoLeftOutKey],
  );

  let allColumns: GridColumnDef<T>[] = orderedColumns;
  if (selection) {
    allColumns = [
      { id: "__select", header: "", cell: () => null, meta: { pinned: "left" } },
      ...allColumns,
    ];
  }
  if (rowActions) {
    allColumns = [...allColumns, { id: "__actions", header: "", cell: () => null, meta: { pinned: "right" } }];
  }

  // KAN-940 — the cells on the inner edge of the pinned columns: the last
  // left-pinned column and the first right-pinned one draw the edge while
  // columns hide on their side (datagrid.css).
  const leftEdgeId = allColumns.filter((c) => c.meta?.pinned === "left").at(-1)?.id;
  const rightEdgeId = allColumns.find((c) => c.meta?.pinned === "right")?.id;
  const pinnedEdge = (columnId: string): "left" | "right" | undefined =>
    columnId === leftEdgeId ? "left" : columnId === rightEdgeId ? "right" : undefined;

  const table = useReactTable({
    data: rows,
    columns: allColumns,
    getCoreRowModel: getCoreRowModel(),
    getRowId,
  });

  const tableRows = table.getRowModel().rows;

  // The footer names the first sort (the drawing's «sortiert nach Standtage ▼»), when the caller
  // gives the words.
  const firstSort = sort[0];
  const sortedColumn = firstSort ? columns.find((c) => columnIdOf(c) === firstSort.field || c.meta?.sortField === firstSort.field) : undefined;
  const sortLine =
    L.sortedBy && firstSort && sortedColumn
      ? L.sortedBy(sortedColumn.meta?.columnLabel ?? (typeof sortedColumn.header === "string" ? sortedColumn.header : firstSort.field), firstSort.direction)
      : null;

  // KAN-578 (Anto, 2026-11-07, option A) — a column without a width of its
  // own (`meta.width` or the user's) is never narrower than its heading, in
  // whatever language: each header measures the width its label and sort
  // indicator need, and the column's header and body cells take it as their
  // minimum. When the columns' minimums exceed the grid, the grid scrolls
  // sideways (Shift + wheel) instead of cutting a heading — before, every
  // unsized column could shrink to 120 px and «KILOMETERSTAND» was clipped.
  // KAN-1158: the header writes that minimum to the column's custom property
  // (`minWidthVar`) on the table; every cell reads it with the floor as fallback.
  // KAN-946: nor than its content, up to 240 px (`useContentWidths`).
  // KAN-1178 — an identifier column that must never be cut (a VIN: 17
  // characters) names its length in `meta.fitChars`, and starts at least
  // that wide in its own cell font.
  const floors = new Map(allColumns.map((column) => [String(column.id), unsizedFloor(column.meta as GridColumnDef<T>["meta"])]));
  const minFloor = (columnId: string) => floors.get(columnId) ?? UNSIZED_MIN_WIDTH;
  const unsizedMinWidth = (columnId: string) =>
    contentMinWidth(cssName(columnId), `var(${minWidthVar(columnId)}, ${minFloor(columnId)}px)`);
  // The table is at least as wide as its columns' minimums together, so the
  // header and every body row (each `width: 100%` of it) span the whole
  // scrollable width: scrolled sideways, a row's divider, hover and selection
  // background and its link still reach the last column.
  const tableMinWidth = sumLengths(
    allColumns.map((column) => {
      const id = String(column.id);
      if (id === "__actions") return ACTION_COLUMN_WIDTH;
      if (id === "__select") return SELECTION_COLUMN_WIDTH;
      return (column.meta as GridColumnDef<T>["meta"])?.width ?? unsizedMinWidth(id);
    }),
  );

  // KAN-582 — every left-pinned column sticks *after* the left-pinned columns
  // before it, never at `left: 0` on top of them: scrolled sideways, the
  // selection checkboxes (40 px) stay reachable beside the pinned identifier,
  // and several pinned columns stand one after the other. A column's share of
  // the offset is its own width when it has one (`meta.width`, the user's
  // resize, the select column's 40 px); an unsized pinned column grows with
  // the grid, so its header writes its rendered width to the
  // column's `renderedWidthVar` and that is used (its minimum until then).
  const stickyLeftOffsets = new Map<string, number | string>();
  {
    const before: (number | string)[] = [];
    for (const column of allColumns) {
      const id = String(column.id);
      const meta = column.meta as GridColumnDef<T>["meta"];
      if (meta?.pinned !== "left") continue;
      stickyLeftOffsets.set(id, sumLengths(before));
      before.push(id === "__select" ? SELECTION_COLUMN_WIDTH : (meta.width ?? `var(${renderedWidthVar(id)}, ${unsizedMinWidth(id)})`));
    }
  }

  // KAN-1158 — the header cells are memoised: what they call back through is
  // stable, reading the caller's latest `onSortChange`, layout and selection.
  const latest = useRef({ onSortChange, columnLayout, onColumnLayoutChange, toggleAll: () => {} });
  const sortChange = useCallback((next: SortSpec[]) => latest.current.onSortChange(next), []);
  const resizeTo = useCallback((columnId: string, width: number) => {
    const { columnLayout: layout, onColumnLayoutChange: change } = latest.current;
    if (layout && change) change(resizeColumn(layout, columnId, width));
  }, []);
  const toggleAllRows = useCallback(() => latest.current.toggleAll(), []);

  const virtualizer = useVirtualizer({
    count: tableRows.length,
    getScrollElement: () => scrollRef.current,
    estimateSize: () => rowHeight,
    overscan: 10,
  });

  // TanStack Virtual caches each index's measured/estimated size and
  // doesn't retroactively re-run estimateSize for already-seen indices
  // just because a re-render changed what it would now return — density
  // changing row height needs an explicit re-measure, or rows keep their
  // old height until they scroll out of and back into view.
  useEffect(() => {
    virtualizer.measure();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [density]);

  // "The next page is prefetched when the user scrolls within 10 rows of
  // the end of the loaded set" (FR-UI-04).
  const virtualItems = virtualizer.getVirtualItems();
  const lastItem = virtualItems.at(-1);
  useContentWidths(scrollRef, rows, allColumns.map((c) => `${c.id}:${c.meta?.width ?? ""}`).join("\n"), virtualItems.length > 0 && !loading);
  useEffect(() => {
    if (!lastItem) return;
    if (lastItem.index >= tableRows.length - 10 && hasNextPage && !fetchingNextPage && !loading) {
      onLoadMore();
    }
  }, [lastItem?.index, tableRows.length, hasNextPage, fetchingNextPage, loading, onLoadMore]);

  const showEmptyFiltered = isFiltered && rows.length === 0 && !loading && !error;
  const showEmpty = !isFiltered && rows.length === 0 && !loading && !error;

  // Selection is against every currently *loaded* row (`rows`), not just
  // the virtualized on-screen window — scrolling shouldn't change what
  // "select all" means.
  const allLoadedIds = rows.map(getRowId);
  const allSelected = selection ? allLoadedIds.length > 0 && allLoadedIds.every((id) => selection.selectedIds.has(id)) : false;
  const someSelected = selection ? allLoadedIds.some((id) => selection.selectedIds.has(id)) : false;
  const toggleAll = () => {
    if (!selection) return;
    selection.onSelectionChange(allSelected ? new Set() : new Set(allLoadedIds));
  };
  latest.current = { onSortChange, columnLayout, onColumnLayoutChange, toggleAll };
  const toggleOne = (id: string) => {
    if (!selection) return;
    const next = new Set(selection.selectedIds);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    selection.onSelectionChange(next);
  };

  // § FR-UI-04 / Keyboard: Shift+wheel scrolls the grid horizontally even
  // on platforms/browsers that don't translate it natively, and Home/End
  // (bubbling up from any focused header cell) jump to the first/last
  // column — both act on the same scroll container the virtualizer reads.
  const onWheel = (event: React.WheelEvent) => {
    if (!event.shiftKey || !scrollRef.current) return;
    event.preventDefault();
    scrollRef.current.scrollLeft += event.deltaY;
  };
  // KAN-1101 (§ Keyboard): the rows' keys (DataGridRow.tsx, `useRowKeys`).
  const { tabStop: focusStop, setFocusIndex, onRowKeyDown } = useRowKeys({
    rowCount: tableRows.length,
    scrollRef,
    scrollToIndex: (index) => virtualizer.scrollToIndex?.(index),
    selection,
    toggleOne,
  });

  // KAN-1101 review: the row the keyboard left may scroll out of the rendered
  // window (or a re-sort may move past it) — then the first rendered row is the
  // tab stop, so Tab always reaches the grid's rows.
  const tabStop = virtualItems.some((item) => item.index === focusStop) ? focusStop : (virtualItems[0]?.index ?? -1);

  const onGridKeyDown = (event: React.KeyboardEvent) => {
    if (!scrollRef.current) return;
    const target = event.target as HTMLElement;
    // KAN-1101 — § Keyboard's Esc chain clears the selection before what
    // encloses the grid closes, wherever focus is in the grid: a row claims
    // its own Escape (DataGridRow); this covers the header — «select all»,
    // a sort button. A text field's Escape (an inline edit's cancel) is its
    // own, as is one closing a popup opened from the grid.
    if (
      event.key === "Escape" &&
      !event.nativeEvent.isComposing &&
      !event.isDefaultPrevented() &&
      selection &&
      selection.selectedIds.size > 0 &&
      event.currentTarget.contains(target) &&
      !target.closest("textarea, select, [contenteditable='true'], input:not([type='checkbox'])") &&
      !escapeBelongsToAPopupInside(target, scrollRef.current)
    ) {
      event.preventDefault();
      selection.onSelectionChange(new Set());
      return;
    }
    // Home/End inside a field in a cell (an inline edit) move its caret, never the grid.
    if (target.closest("input, textarea, select, [contenteditable='true']")) return;
    if (event.key === "Home") {
      event.preventDefault();
      scrollRef.current.scrollLeft = 0;
    } else if (event.key === "End") {
      event.preventDefault();
      scrollRef.current.scrollLeft = scrollRef.current.scrollWidth;
    }
  };

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        border: `1px solid ${slate[2]}`,
        borderRadius: radius.lg,
        backgroundColor: white,
        overflow: "hidden",
      }}
    >
      <AutoLeftOutContext.Provider value={autoLeftOutValue}>{toolbar}</AutoLeftOutContext.Provider>
      {refetching && <div className="dg-refetch-bar" aria-hidden="true" />}
      <div
        ref={scrollRef}
        onWheel={onWheel}
        onKeyDown={onGridKeyDown}
        onScroll={measureHiddenSides}
        onMouseMove={showCutCellText}
        data-hidden-left={hiddenSides.left || undefined}
        data-hidden-right={hiddenSides.right || undefined}
        // KAN-1178: `dg-scroll` keeps the scrollbars drawn (datagrid.css) —
        // an overlay scrollbar that hides left columns out of view unseen.
        className="dg-scroll"
        style={{ overflow: "auto", maxHeight: "70vh" }}
      >
        {/* Virtualized rows are absolutely positioned, which real <table>
            elements can't host correctly (the browser's table layout
            algorithm fights it, and <div>/<a> aren't valid <tbody>
            children anyway) — a div grid with ARIA table roles keeps the
            same semantics/accessibility without that conflict, the
            standard pattern for a virtualized table. */}
        <div role="table" aria-label={ariaLabel} aria-rowcount={total ?? rows.length} style={{ width: "100%", minWidth: tableMinWidth }}>
          {/* The open heading editor reads the caller's latest filters through this context, so it
              follows every edit while the memoised headings re-render only for what they show. */}
          <HeadingFiltersContext.Provider value={headingFilters}>
          <div role="rowgroup" style={{ position: "sticky", top: 0, zIndex: 2 }}>
            {table.getHeaderGroups().map((headerGroup) => (
              <div role="row" key={headerGroup.id} style={{ display: "flex" }}>
                {headerGroup.headers.map((header) => {
                  const meta = header.column.columnDef.meta as GridColumnDef<T>["meta"];
                  const isActions = header.column.id === "__actions";
                  const isSelect = header.column.id === "__select";
                  // The select column exists only with a `selection`.
                  if (isSelect && selection) {
                    return (
                      <SelectHeaderCell
                        key={header.id}
                        checked={allSelected}
                        indeterminate={someSelected && !allSelected}
                        label={selection.selectAllLabel}
                        onChange={toggleAllRows}
                        pinnedEdge={pinnedEdge(header.column.id)}
                      />
                    );
                  }
                  const columnId = header.column.id;
                  const name = meta?.columnLabel ?? (typeof header.column.columnDef.header === "string" ? header.column.columnDef.header : columnId);
                  const filtered = headingFilters?.filteredIds.has(columnId) ?? false;
                  const signLabel =
                    !isActions && headingFilters?.columnIds.has(columnId)
                      ? filtered
                        ? headingFilters.labels.change(name)
                        : headingFilters.labels.open(name)
                      : undefined;
                  return (
                    <HeaderCell
                      key={header.id}
                      columnId={columnId}
                      label={isActions ? "" : flexRender(header.column.columnDef.header, header.getContext())}
                      sortField={isActions ? undefined : sortableFields ? (sortableFields.has(columnId) ? columnId : undefined) : meta?.sortField}
                      sort={sort}
                      onSortChange={sortChange}
                      pinned={isActions ? "right" : meta?.pinned}
                      stickyLeft={stickyLeftOffsets.get(columnId)}
                      pinnedEdge={pinnedEdge(columnId)}
                      align={meta?.align}
                      width={isActions ? ACTION_COLUMN_WIDTH : meta?.width}
                      grow={!isActions && meta?.grow}
                      minWidth={unsizedMinWidth(columnId)}
                      basis={contentBasis(cssName(columnId))}
                      minVar={isActions ? undefined : minWidthVar(columnId)}
                      minFloor={minFloor(columnId)}
                      widthVar={meta?.pinned === "left" && meta.width === undefined ? renderedWidthVar(columnId) : undefined}
                      onResize={columnLayout && onColumnLayoutChange ? resizeTo : undefined}
                      filterSignLabel={signLabel}
                      filtered={filtered}
                    />
                  );
                })}
              </div>
            ))}
          </div>
          </HeadingFiltersContext.Provider>
          {/* KAN-917: while loading, the rowgroup is as tall as its skeleton rows — at the
           * virtualizer's 0 px they hung in an empty band the user read as a blank grid. */}
          <div
            role="rowgroup"
            // Busy while it loads or fetches the next page: what a screen reader announces, and the
            // marker the recorded drives wait for before a screenshot (KAN-1213).
            aria-busy={loading || fetchingNextPage || undefined}
            style={{ height: loading ? SKELETON_ROWS * rowHeight : virtualizer.getTotalSize(), position: "relative" }}
          >
            {loading
              ? Array.from({ length: SKELETON_ROWS }).map((_, i) => (
                  <SkeletonRow key={`initial-skeleton-${i}`} height={rowHeight} top={i * rowHeight} columns={allColumns.length} />
                ))
              : virtualItems.map((virtualRow) => {
                  const row = tableRows[virtualRow.index];
                  const href = rowHref?.(row.original);
                  const rowId = getRowId(row.original);
                  const isSelected = selection?.selectedIds.has(rowId) ?? false;
                  return (
                    <Row
                      key={row.id}
                      index={virtualRow.index}
                      tabStop={virtualRow.index === tabStop}
                      holdsSelection={(selection?.selectedIds.size ?? 0) > 0}
                      onFocus={() => setFocusIndex(virtualRow.index)}
                      onKeyDown={(event) =>
                        onRowKeyDown(event, virtualRow.index, href, rowId, onRowActivate ? () => onRowActivate(row.original) : undefined)
                      }
                      style={{
                        position: "absolute",
                        top: 0,
                        left: 0,
                        width: "100%",
                        height: virtualRow.size,
                        transform: `translateY(${virtualRow.start}px)`,
                        // ADR-377 (7), KAN-1304: calm rows — only the selection colours a row; a row
                        // that needs attention says so in words in its own status cell.
                        backgroundColor: isSelected ? purple[0] : undefined,
                      }}
                      href={href}
                      Link={Link}
                      onActivate={onRowActivate ? () => onRowActivate(row.original) : undefined}
                    >
                      {row.getVisibleCells().map((cell) => {
                        const meta = cell.column.columnDef.meta as GridColumnDef<T>["meta"];
                        const isActions = cell.column.id === "__actions";
                        const isSelect = cell.column.id === "__select";
                        if (isSelect && selection) {
                          return (
                            <SelectCell key={cell.id} pinnedEdge={pinnedEdge(cell.column.id)}>
                              <SelectRowCheckbox
                                checked={isSelected}
                                label={selection.selectRowLabel(row.original)}
                                onChange={() => toggleOne(rowId)}
                                holdsSelection={(selection?.selectedIds.size ?? 0) > 0}
                              />
                            </SelectCell>
                          );
                        }
                        return (
                          <Cell key={cell.id} ownClick={isActions} pinned={isActions ? "right" : meta?.pinned} stickyLeft={stickyLeftOffsets.get(cell.column.id)} pinnedEdge={pinnedEdge(cell.column.id)} mono={meta?.mono} align={meta?.align} width={isActions ? ACTION_COLUMN_WIDTH : meta?.width} grow={!isActions && meta?.grow} minWidth={unsizedMinWidth(cell.column.id)} fitName={cssName(cell.column.id)}>
                            {isActions && rowActions ? (
                              <RowMenu
                                groups={rowActions(row.original)}
                                ariaLabel={L.rowActionsLabel}
                                link={href && rowMenuLinkLabels ? { href, labels: rowMenuLinkLabels } : undefined}
                              />
                            ) : meta?.secondary ? (
                              // § Composite cells (UI/UX Specification, revised
                              // 2026-08-16; FR-UI-03): the second fact sits on the
                              // SAME line as the first, as «Primary · secondary»
                              // in meta type — never dropped (KAN-577), never
                              // stacked: rows are one line at both heights
                              // (ADR-377 (6), KAN-1204 PR 4a).
                              // The primary is the column's fact and keeps
                              // priority (KAN-573; Anto, 2026-11-07, option A):
                              // it takes its own width up to the whole cell and
                              // never shrinks while the secondary has width
                              // left; the secondary — its «·» included —
                              // shrinks to an ellipsis, down to nothing, before
                              // a single character of the primary is cut.
                              <InlineComposite secondary={meta.secondary(row.original)}>
                                {flexRender(cell.column.columnDef.cell, cell.getContext())}
                              </InlineComposite>
                            ) : (
                              <CellText style={PLAIN_CELL_PRIMARY_STYLE}>
                                {flexRender(cell.column.columnDef.cell, cell.getContext())}
                              </CellText>
                            )}
                          </Cell>
                        );
                      })}
                    </Row>
                  );
                })}
            {fetchingNextPage &&
              Array.from({ length: 3 }).map((_, i) => (
                <SkeletonRow
                  key={`next-skeleton-${i}`}
                  height={rowHeight}
                  top={virtualizer.getTotalSize() + i * rowHeight}
                  columns={allColumns.length}
                />
              ))}
          </div>
          {totals && !loading && rows.length > 0 && (
            // ADR-377 (7): a list with sums has a totals row — under the rows, held at the bottom
            // of the scrolling area, each figure in its own column's cell.
            <div role="rowgroup" data-dg-totals="" style={{ position: "sticky", bottom: 0, zIndex: 2 }}>
              <div
                role="row"
                aria-label={totals.label}
                style={{ display: "flex", alignItems: "center", minHeight: rowHeight, backgroundColor: slate25, borderTop: `1px solid ${slate[2]}`, fontWeight: 600 }}
              >
                {table.getVisibleLeafColumns().map((column) => {
                  const meta = column.columnDef.meta as GridColumnDef<T>["meta"];
                  const isActions = column.id === "__actions";
                  if (column.id === "__select") return <SelectCell key={column.id} pinnedEdge={pinnedEdge(column.id)} background={slate25}>{null}</SelectCell>;
                  return (
                    <Cell key={column.id} pinned={isActions ? "right" : meta?.pinned} stickyLeft={stickyLeftOffsets.get(column.id)} pinnedEdge={pinnedEdge(column.id)} mono={meta?.mono} align={meta?.align} width={isActions ? ACTION_COLUMN_WIDTH : meta?.width} grow={!isActions && meta?.grow} minWidth={unsizedMinWidth(column.id)} fitName={cssName(column.id)} background={slate25}>
                      {isActions ? null : <CellText style={PLAIN_CELL_PRIMARY_STYLE}>{totals.cells[column.id] ?? null}</CellText>}
                    </Cell>
                  );
                })}
              </div>
            </div>
          )}
        </div>

        {error && (
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: spacing.sm,
              padding: spacing.lg,
              color: semantic.destructive.text,
              fontSize: 14,
            }}
          >
            <CircleAlert size={18} />
            <span>{error}</span>
            {onRetry && (
              <button
                type="button"
                onClick={onRetry}
                style={{
                  marginLeft: "auto",
                  border: `1px solid ${slate[2]}`,
                  borderRadius: radius.sm,
                  padding: `${spacing.xs} ${spacing.sm}`,
                  background: white,
                  cursor: "pointer",
                  fontSize: 13,
                }}
              >
                {L.retry}
              </button>
            )}
          </div>
        )}

        {showEmpty && <EmptyState config={emptyState} />}
        {showEmptyFiltered && <EmptyState config={emptyFilteredState ?? emptyState} />}
      </div>

      <div
        style={{
          height: 36,
          flexShrink: 0,
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          padding: `0 ${spacing.md}`,
          borderTop: `1px solid ${slate[2]}`,
          backgroundColor: slate25,
          fontSize: 12,
          color: slate[5],
        }}
      >
        <span>
          {/* KAN-917: no «0 shown» while the first page is still coming. */}
          {loading
            ? L.loadingMore
            : total === null
              ? L.showing(rows.length)
              : L.showingOfTotal(rows.length, `${formatNumber(total)}${totalIsEstimate ? "+" : ""}`)}
          {!loading && sortLine && `, ${sortLine}`}
        </span>
        {fetchingNextPage && <span>{L.loadingMore}</span>}
      </div>
    </div>
  );
}

/** § Composite cells, one line (`compact`, `default`): «Primary · secondary».
 * A row without a secondary fact shows the primary alone, with no stray «·». */
function InlineComposite({ children, secondary }: { children: ReactNode; secondary: ReactNode }) {
  const hasSecondary = secondary !== null && secondary !== undefined && secondary !== "" && secondary !== false;
  return (
    <div data-composite="inline" style={{ display: "flex", alignItems: "baseline", gap: spacing.xs, minWidth: 0 }}>
      <span data-composite-part="primary" style={INLINE_COMPOSITE_PRIMARY_STYLE}>
        {children}
      </span>
      {hasSecondary && (
        <span data-composite-part="secondary" style={INLINE_COMPOSITE_SECONDARY_STYLE}>
          {/* The «·» is presentation: a screen reader reads the two facts, not the dot. */}
          <span aria-hidden="true">{"· "}</span>
          {secondary}
        </span>
      )}
    </div>
  );
}

function Cell({
  children,
  pinned,
  stickyLeft,
  pinnedEdge,
  ownClick,
  mono,
  align,
  width,
  grow,
  minWidth,
  fitName,
  background,
}: {
  /** The row menu's cell: a click on it is never the row's (KAN-946). */
  ownClick?: boolean;
  children: ReactNode;
  pinned?: "left" | "right";
  /** As the header's: after the left-pinned columns before it (KAN-582). */
  stickyLeft?: number | string;
  /** The inner edge of the pinned columns (KAN-940, datagrid.css). */
  pinnedEdge?: "left" | "right";
  mono?: boolean;
  align?: "left" | "right";
  width?: number;
  /** A sized column that shares the spare width (`GridColumnMeta.grow`). */
  grow?: boolean;
  /** An unsized column's minimum (KAN-578, KAN-946), the same as its header's. */
  minWidth: string;
  /** The column's name in its custom properties: an unsized one's content is measured under it. */
  fitName: string;
  /** A pinned cell's background (white in a row; the totals row's own colour). */
  background?: string;
}) {
  return (
    <div
      role="cell"
      data-pinned-edge={pinnedEdge}
      data-dg-own-click={ownClick ? "" : undefined}
      style={{
        position: pinned ? "sticky" : undefined,
        left: pinned === "left" ? (stickyLeft ?? 0) : undefined,
        right: pinned === "right" ? 0 : undefined,
        backgroundColor: pinned ? (background ?? white) : undefined,
        width: width ?? "1%",
        flex: columnFlex(width, grow, contentBasis(fitName)),
        minWidth: width ?? minWidth,
        // KAN-1302: the cell fills its row's height above the divider and centres its one line
        // there, as `SelectCell` does: padded above and below (8 px around a line of about
        // 20 px) it was taller than a compact row (32 px), and a pinned cell's white background
        // covered the row's divider. Stretched, a pinned cell also covers the whole height, so
        // what scrolls under it sideways never shows above or below it.
        alignSelf: "stretch",
        display: "flex",
        alignItems: "center",
        fontFamily: mono ? "ui-monospace, SF Mono, Menlo, monospace" : undefined,
        // Cut at its sides only: `clip` (unlike `hidden`) leaves the other axis visible, so a
        // control's focus halo (the row menu's «⋯», 28 px in a compact row) is not cut above and
        // below. The block inside keeps its own `hidden` for the «…».
        overflowX: "clip",
        overflowY: "visible",
      }}
    >
      {/* The one line, laid out as the cell itself was before (a block: its text aligned, cut
          with «…»), now the flex cell's only child. It carries the cell's side padding and
          `CELL_TEXT_FOCUS_ROOM`'s 4 px above and below, so a line's focus ring is never clipped. */}
      <div
        {...(width === undefined ? { [FIT_ATTRIBUTE]: fitName } : {})}
        style={{
          flex: "1 1 auto",
          minWidth: 0,
          padding: `${CELL_TEXT_FOCUS_ROOM.padding}px ${spacing.md}`,
          textAlign: align ?? "left",
          overflow: "hidden",
          textOverflow: "ellipsis",
          whiteSpace: "nowrap",
        }}
      >
        {/* KAN-710: content that shows more than its one line (an inline
            edit's refusal) shows it outside the clipping cell. */}
        <GridCellContext.Provider value={true}>{children}</GridCellContext.Provider>
      </div>
    </div>
  );
}

/**
 * KAN-1178 — one line of a plain cell, cut with «…» when it does not fit; a
 * cut line names its full text on hover (`cellTitle.ts`, on the row link the
 * pointer is on, set only while cut).
 */
function CellText({ style, children }: { style: CSSProperties; children: ReactNode }) {
  return (
    <div style={style} {...{ [CELL_TEXT_ATTRIBUTE]: "" }}>
      {children}
    </div>
  );
}
