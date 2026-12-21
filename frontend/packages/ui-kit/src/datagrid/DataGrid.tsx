import { createContext, memo, useCallback, useContext, useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { Popover } from "@mantine/core";
import { flexRender, getCoreRowModel, useReactTable } from "@tanstack/react-table";
import { useVirtualizer } from "@tanstack/react-virtual";
import { ChevronDown, ChevronsUpDown, ChevronUp, CircleAlert, ListFilter } from "lucide-react";
import { purple, radius, semantic, slate, slate25, spacing, white } from "../tokens";
import { RowMenu, type RowMenuGroups, type RowMenuLinkLabels } from "../components/RowMenu";
import { formatNumber } from "../format/swissNumber";
import { cycleSort } from "./sorting";
import { GridCellContext } from "./cellContainment";
import { resizeColumn, resolveColumnLayout, type ColumnLayoutState, type ColumnRegistryEntry } from "./columnLayout";
import { EmptyState, SkeletonRow, SKELETON_ROWS } from "./DataGridPlaceholders";
import "./datagrid.css";
import { Row, useRowKeys, type LinkLike } from "./DataGridRow";
import { SELECTION_COLUMN_WIDTH, SelectCell, SelectHeaderCell, SelectRowCheckbox } from "./DataGridSelection";
import { useHiddenSides } from "./useHiddenSides";
import { CELL_TEXT_ATTRIBUTE, showCutCellText } from "./cellTitle";
import { ROW_HEIGHT, type Density, type EmptyStateConfig, type GridColumnDef, type GridColumnMeta, type SortSpec } from "./types";
import { escapeBelongsToAPopupInside } from "../shell/escapeOwnership";


const ACTION_COLUMN_WIDTH = 48;
/** The narrowest an unsized column gets — unless its heading needs more. */
const UNSIZED_MIN_WIDTH = 120;
/** A header cell's horizontal padding (`spacing.md` on each side). */
const HEADER_PADDING_X = 28;
/** The room a heading's filter sign takes beside its text (16px and its 3px inset, KAN-1204). */
const FILTER_SIGN_ROOM = 19;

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

/** A body cell's font size, and the advance of one character of the
 * monospace stack at that size (0.6 em in SF Mono, Menlo and DejaVu Sans
 * Mono; 0.61 leaves a pixel of slack). `meta.fitChars` sizes by it (KAN-1178). */
const CELL_FONT_SIZE = 14;
const MONO_CHAR_EM = 0.61;
/** A proportional font's widest digit or capital is about as wide (VINs and
 * numbers are the identifiers `fitChars` is for). */
const SANS_CHAR_EM = 0.62;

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
const PLAIN_CELL_SECONDARY_STYLE: CSSProperties = { ...NO_WRAP_ELLIPSIS, ...CELL_TEXT_FOCUS_ROOM, fontSize: 12, color: slate[5] };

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
}

/** The headings' filter signs (ADR-377 (2); KAN-1204, UIR-01 PR 3d). */
export interface HeadingFilters {
  /** The columns that offer the one filter editor: a filter field's id is its column's id. */
  columnIds: ReadonlySet<string>;
  /** The columns holding a filter: their heading is marked (purple, a 2px purple line under it). */
  filteredIds: ReadonlySet<string>;
  /** The caller's `FilterEditor` for a column, wired as in «Filter»; `onClose` closes the popover
   * and returns the focus to the heading's sign. */
  renderEditor: (columnId: string, onClose: () => void) => ReactNode;
  /** The sign's accessible name, translated by the caller (KAN-364): «Filtern, sortieren,
   * ausblenden: Status»; on a filtered column «Filter ändern: Status». */
  labels: { open: (column: string) => string; change: (column: string) => string };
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
   * state, from `ColumnConfigPanel`. Omit for a grid that renders its
   * `columns` prop exactly as given, with no user layout control at all —
   * the two are fully independent; the fixed-order columns of a grid that
   * hasn't adopted this yet are completely unaffected. */
  columnLayout?: ColumnLayoutState;
  onColumnLayoutChange?: (layout: ColumnLayoutState) => void;
  /** The list's toolbar line (`GridToolbar`; ADR-377 (1), KAN-1204), drawn first on the grid's
   * own card, above the headings. Omit on a grid that has none or keeps the old `ActionBar`
   * above its card. */
  toolbar?: ReactNode;
  /** Each filterable heading's sign, opening the one filter editor for its column. Omit on a grid
   * still on the Filter Builder. */
  headingFilters?: HeadingFilters;
  labels: DataGridLabels;
  /** The grid's accessible name (its `role="table"`), in the UI language —
   * for a screen that holds more than one list, or names its list (a
   * category tab's label). Omit where the page's heading names the grid. */
  ariaLabel?: string;
  /** A row that needs attention as a whole — a reference value missing a
   * language (KAN-516): its background is the semantic destructive surface,
   * explained by the row's own status cell. A selected row keeps the
   * selection colour. Omit for a grid whose rows carry no tone. */
  rowTone?: (row: T) => "destructive" | undefined;
}

/**
 * § Overviews — The Data Grid. "The single most important pattern in the
 * DMS." TanStack Table (headless, column model) + TanStack Virtual
 * (windowed rendering) rendered entirely with our own Mantine/token-based
 * markup, per the doc's stack decision.
 */
export function DataGrid<T>({
  columns,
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
  headingFilters,
  labels,
  ariaLabel,
  rowTone,
}: DataGridProps<T>) {
  const L = labels;
  const Link = linkComponent;
  const scrollRef = useRef<HTMLDivElement>(null);
  // KAN-940 — which sides hide scrolled-out columns (useHiddenSides.ts).
  const { hiddenSides, measureHiddenSides } = useHiddenSides(scrollRef);
  const rowHeight = ROW_HEIGHT[density];

  // § Columns (ADR-060) — reorder/hide/resize/pin only ever applies on top
  // of the caller's own `columns`; a grid with no `columnLayout` renders
  // them exactly as given, unchanged from before this existed.
  let orderedColumns: GridColumnDef<T>[] = columns;
  if (columnLayout) {
    const registry: ColumnRegistryEntry[] = columns.map((c) => {
      const meta = c.meta as GridColumnMeta<T> | undefined;
      const id = String(c.id ?? ("accessorKey" in c ? c.accessorKey : ""));
      return {
        id,
        label: meta?.columnLabel ?? (typeof c.header === "string" ? c.header : id),
        defaultVisible: meta?.defaultVisible ?? true,
        locked: meta?.locked,
      };
    });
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

  // KAN-578 (Anto, 2026-11-07, option A) — a column without a width of its
  // own (`meta.width` or the user's) is never narrower than its heading, in
  // whatever language: each header measures the width its label and sort
  // indicator need, and the column's header and body cells take it as their
  // minimum. When the columns' minimums exceed the grid, the grid scrolls
  // sideways (Shift + wheel) instead of cutting a heading — before, every
  // unsized column could shrink to 120 px and «KILOMETERSTAND» was clipped.
  // KAN-1158: the header writes that minimum to the column's custom property
  // (`minWidthVar`) on the table; every cell reads it with the floor as fallback.
  // KAN-1178 — an identifier column that must never be cut (a VIN: 17
  // characters) names its length in `meta.fitChars`, and starts at least
  // that wide in its own cell font.
  const fitCharsWidth = new Map<string, number>();
  for (const column of allColumns) {
    const meta = column.meta as GridColumnDef<T>["meta"];
    if (meta?.fitChars) {
      const em = meta.mono ? MONO_CHAR_EM : SANS_CHAR_EM;
      fitCharsWidth.set(String(column.id), Math.ceil(meta.fitChars * CELL_FONT_SIZE * em) + HEADER_PADDING_X);
    }
  }
  const minFloor = (columnId: string) => Math.max(UNSIZED_MIN_WIDTH, fitCharsWidth.get(columnId) ?? 0);
  const unsizedMinWidth = (columnId: string) => `var(${minWidthVar(columnId)}, ${minFloor(columnId)}px)`;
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
  // the grid (`flex: 1 1 0`), so its header writes its rendered width to the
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
      {toolbar}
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
                      minWidth={unsizedMinWidth(columnId)}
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
                        backgroundColor: isSelected
                          ? purple[0]
                          : rowTone?.(row.original) === "destructive"
                            ? semantic.destructive.surface
                            : undefined,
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
                          <Cell key={cell.id} ownClick={isActions} pinned={isActions ? "right" : meta?.pinned} stickyLeft={stickyLeftOffsets.get(cell.column.id)} pinnedEdge={pinnedEdge(cell.column.id)} mono={meta?.mono} align={meta?.align} width={isActions ? ACTION_COLUMN_WIDTH : meta?.width} minWidth={unsizedMinWidth(cell.column.id)}>
                            {isActions && rowActions ? (
                              <RowMenu
                                groups={rowActions(row.original)}
                                ariaLabel={L.rowActionsLabel}
                                link={href && rowMenuLinkLabels ? { href, labels: rowMenuLinkLabels } : undefined}
                              />
                            ) : density !== "comfortable" && meta?.secondary ? (
                              // § Composite cells (UI/UX Specification, revised
                              // 2026-08-16; FR-UI-03): at `compact` and
                              // `default` the second fact sits on the SAME
                              // line as the first, as «Primary · secondary»
                              // in meta type — never dropped (KAN-577; before,
                              // `compact` dropped it). Only `comfortable`
                              // stacks them.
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
                              <>
                                <CellText style={PLAIN_CELL_PRIMARY_STYLE}>
                                  {flexRender(cell.column.columnDef.cell, cell.getContext())}
                                </CellText>
                                {density === "comfortable" && meta?.secondary && (
                                  <CellText style={PLAIN_CELL_SECONDARY_STYLE}>{meta.secondary(row.original)}</CellText>
                                )}
                              </>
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
        </span>
        {fetchingNextPage && <span>{L.loadingMore}</span>}
      </div>
    </div>
  );
}

const HeaderCell = memo(function HeaderCell({
  columnId,
  label,
  sortField,
  sort,
  onSortChange,
  pinned,
  stickyLeft,
  pinnedEdge,
  align,
  width,
  minWidth,
  minVar,
  minFloor,
  widthVar,
  onResize,
  filterSignLabel,
  filtered,
}: {
  columnId: string;
  label: ReactNode;
  sortField?: string;
  sort: SortSpec[];
  onSortChange: (sort: SortSpec[]) => void;
  pinned?: "left" | "right";
  /** A left-pinned column's sticky offset: the widths of the left-pinned
   * columns before it (KAN-582), a `calc()` while one of them is measured. */
  stickyLeft?: number | string;
  /** The inner edge of the pinned columns (KAN-940, datagrid.css). */
  pinnedEdge?: "left" | "right";
  align?: "left" | "right";
  width?: number;
  /** An unsized column's minimum (KAN-578): its `minVar`, the floor until measured. */
  minWidth: string;
  /** Where the header writes the width the label and sort indicator need,
   * never less than `minFloor` (KAN-578, KAN-1158). */
  minVar?: string;
  minFloor: number;
  /** Where the header writes its rendered width — an unsized left-pinned
   * column's share of the next pinned column's offset (KAN-582). */
  widthVar?: string;
  /** Present only when the caller wired `columnLayout` +
   * `onColumnLayoutChange` — renders the resize handle at all only then,
   * since without it there's nowhere to persist the result. */
  onResize?: (columnId: string, width: number) => void;
  /** The filter sign's accessible name; omitted: the column offers no filter editor. */
  filterSignLabel?: string;
  /** The column holds a filter: the heading is marked. */
  filtered: boolean;
}) {
  const headingRef = useRef<HTMLSpanElement>(null);
  const cellRef = useRef<HTMLDivElement>(null);
  // KAN-1158 — a measurement goes to the table's custom property, never to
  // React state: it re-lays the grid out without a second commit. Written in a
  // layout effect, before the browser paints.
  useLayoutEffect(() => {
    const element = cellRef.current;
    if (!element || !widthVar) return;
    const measure = () => writeLength(element, widthVar, element.getBoundingClientRect().width);
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, [widthVar]);
  const sortIndex = sortField ? sort.findIndex((s) => s.field === sortField) : -1;
  // Measured when what the heading shows changes — its label (a language
  // switch), whether it is sortable at all (the indicator appears: a column on
  // screen before the grid schema arrives, KAN-1223), the sort indicator and its
  // ordinal — never on a scroll. A heading that measures 0 (hidden; every
  // heading in jsdom) keeps the floor.
  const ordinal = sort.length > 1 && sortIndex !== -1 ? sortIndex + 1 : 0;
  const sortable = sortField !== undefined;
  // The filter sign takes room at the edge opposite the text, so it never covers the label.
  const hasSign = filterSignLabel !== undefined;
  const signSide = align === "right" ? "Left" : "Right";
  useLayoutEffect(() => {
    const heading = headingRef.current;
    if (heading && cellRef.current && minVar) {
      const room = HEADER_PADDING_X + (hasSign ? FILTER_SIGN_ROOM : 0);
      writeLength(cellRef.current, minVar, Math.max(minFloor, Math.ceil(heading.scrollWidth + room)));
    }
  }, [label, sortable, sortIndex, ordinal, minVar, minFloor, hasSign]);
  const isSorted = sortIndex !== -1;
  const direction = isSorted ? sort[sortIndex].direction : null;

  const handleActivate = (additive: boolean) => {
    if (!sortField) return;
    onSortChange(cycleSort(sort, sortField, additive));
  };

  // § U-10: sortability is separate from visibility. Only a column with a
  // `sortField` is sortable at all — everything else renders no sort
  // affordance and no `aria-sort`, rather than an inert "none" that
  // implies clicking might do something.
  const ariaSort = !sortField ? undefined : isSorted ? (direction === "asc" ? "ascending" : "descending") : "none";

  return (
    <div
      ref={cellRef}
      role="columnheader"
      aria-sort={ariaSort}
      data-pinned-edge={pinnedEdge}
      data-filtered={filtered || undefined}
      className="dg-th"
      style={{
        position: pinned ? "sticky" : "relative",
        left: pinned === "left" ? (stickyLeft ?? 0) : undefined,
        right: pinned === "right" ? 0 : undefined,
        zIndex: pinned ? 3 : undefined,
        width: width ?? "1%",
        flex: width ? `0 0 ${width}px` : "1 1 0",
        minWidth: width ?? minWidth,
        textAlign: align ?? "left",
        padding: `${spacing.sm} ${spacing.md}`,
        ...(hasSign ? { [`padding${signSide}`]: `calc(${spacing.md} + ${FILTER_SIGN_ROOM}px)` } : {}),
        backgroundColor: slate25,
        borderBottom: `1px solid ${slate[2]}`,
        // A filtered heading (the drawing): purple, a 2px purple line under it, drawn inside the
        // cell so the heading keeps its height.
        boxShadow: filtered ? `inset 0 -2px 0 ${purple[6]}` : undefined,
        fontSize: 11,
        fontWeight: 700,
        letterSpacing: "0.7px",
        textTransform: "uppercase",
        color: filtered ? purple[7] : slate[5],
        whiteSpace: "nowrap",
        cursor: sortField ? "pointer" : undefined,
        userSelect: "none",
      }}
      tabIndex={sortField ? 0 : undefined}
      onClick={sortField ? (e) => handleActivate(e.shiftKey) : undefined}
      onKeyDown={
        sortField
          ? (e) => {
              // The heading's own keys: never those of its filter sign or the editor it opened.
              if (e.target !== e.currentTarget) return;
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                handleActivate(e.shiftKey);
              }
            }
          : undefined
      }
    >
      <span ref={headingRef} data-heading-label="" style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
        {label}
        {sortField && (
          <>
            {isSorted ? (
              direction === "asc" ? (
                <ChevronUp size={14} color={purple[6]} />
              ) : (
                <ChevronDown size={14} color={purple[6]} />
              )
            ) : (
              <ChevronsUpDown size={14} color={slate[4]} />
            )}
            {sort.length > 1 && isSorted && (
              <span style={{ fontSize: 9, fontWeight: 700, color: purple[6] }}>{sortIndex + 1}</span>
            )}
          </>
        )}
      </span>
      {filterSignLabel && (
        <FilterSign
          columnId={columnId}
          label={filterSignLabel}
          filtered={filtered}
          side={align === "right" ? "left" : "right"}
        />
      )}
      {onResize && <ResizeHandle onResizeEnd={(resized) => onResize(columnId, resized)} />}
    </div>
  );
});

/** The grid's `headingFilters`, for the open heading editor alone (its only reader). */
const HeadingFiltersContext = createContext<HeadingFilters | undefined>(undefined);

/** The caller's editor for a column, re-rendered with every change of the caller's filters (the
 * heading around it is memoised, KAN-1158). */
function HeadingEditor({ columnId, onClose }: { columnId: string; onClose: () => void }) {
  const headingFilters = useContext(HeadingFiltersContext);
  return <>{headingFilters?.renderEditor(columnId, onClose) ?? null}</>;
}

/**
 * A heading's slim filter sign (ADR-377 (2); the drawing's `gfb`): at the edge opposite the heading
 * text, shown on hover and on keyboard focus (always while filtered or open; datagrid.css), a Tab
 * stop of its own. It opens the one filter editor for its column in a popover; Escape or the
 * editor's close returns the focus to the sign. A click or key inside never sorts the heading.
 */
function FilterSign({
  columnId,
  label,
  filtered,
  side,
}: {
  columnId: string;
  label: string;
  filtered: boolean;
  side: "left" | "right";
}) {
  const [opened, setOpened] = useState(false);
  const signRef = useRef<HTMLButtonElement>(null);
  const close = useCallback(() => {
    setOpened(false);
    signRef.current?.focus();
  }, []);
  const on = filtered || opened;
  return (
    <Popover opened={opened} onChange={setOpened} position="bottom-start" shadow="md" trapFocus returnFocus withinPortal>
      <Popover.Target>
        <button
          ref={signRef}
          type="button"
          className="dg-filter-sign"
          data-on={on || undefined}
          aria-label={label}
          aria-expanded={opened}
          onClick={(e) => {
            e.stopPropagation();
            setOpened((o) => !o);
          }}
          style={{
            position: "absolute",
            top: 0,
            // Above a filtered heading's 2px purple line, which stays whole under the sign.
            bottom: filtered ? 2 : 0,
            [side]: side === "right" ? 3 : 0,
            width: 16,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            padding: 0,
            border: 0,
            [side === "right" ? "borderLeft" : "borderRight"]: `1px solid ${slate[2]}`,
            background: on ? purple[1] : slate[1],
            color: on ? purple[7] : slate[6],
            cursor: "pointer",
          }}
        >
          <ListFilter size={11} aria-hidden="true" />
        </button>
      </Popover.Target>
      {/* In a portal, yet inside the heading in React's tree: its clicks and keys stop here, so none
          sorts the column or moves the grid (Home/End). */}
      <Popover.Dropdown
        onClick={(e) => e.stopPropagation()}
        onKeyDown={(e) => {
          e.stopPropagation();
          if (e.key === "Escape") close();
        }}
        style={{ padding: spacing.sm }}
      >
        <HeadingEditor columnId={columnId} onClose={close} />
      </Popover.Dropdown>
    </Popover>
  );
}

/** Sets a header's measured length on its table, when it changed (KAN-1158). */
function writeLength(headerCell: HTMLElement, name: string, pixels: number) {
  const table = headerCell.closest<HTMLElement>('[role="table"]');
  const value = `${pixels}px`;
  if (table && table.style.getPropertyValue(name) !== value) table.style.setProperty(name, value);
}

function ResizeHandle({ onResizeEnd }: { onResizeEnd: (width: number) => void }) {
  const onMouseDown = (event: React.MouseEvent<HTMLDivElement>) => {
    event.preventDefault();
    event.stopPropagation(); // never trigger the header's own sort click
    const headerEl = event.currentTarget.parentElement;
    const startWidth = headerEl?.getBoundingClientRect().width ?? 120;
    const startX = event.clientX;
    let currentWidth = startWidth;

    const onMouseMove = (moveEvent: MouseEvent) => {
      currentWidth = Math.max(60, startWidth + (moveEvent.clientX - startX));
    };
    const onMouseUp = () => {
      window.removeEventListener("mousemove", onMouseMove);
      window.removeEventListener("mouseup", onMouseUp);
      onResizeEnd(currentWidth);
    };
    window.addEventListener("mousemove", onMouseMove);
    window.addEventListener("mouseup", onMouseUp);
  };

  return (
    <div
      className="dg-resize-handle"
      aria-hidden="true"
      onMouseDown={onMouseDown}
      onClick={(e) => e.stopPropagation()} // a resize drag's own trailing click must not also toggle sort
    />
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
  minWidth,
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
  /** An unsized column's minimum (KAN-578), the same as its header's. */
  minWidth: string;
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
        backgroundColor: pinned ? white : undefined,
        width: width ?? "1%",
        flex: width ? `0 0 ${width}px` : "1 1 0",
        minWidth: width ?? minWidth,
        padding: `${spacing.sm} ${spacing.md}`,
        fontFamily: mono ? "ui-monospace, SF Mono, Menlo, monospace" : undefined,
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
