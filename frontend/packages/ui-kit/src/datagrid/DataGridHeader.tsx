import { createContext, memo, useCallback, useContext, useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { Popover } from "@mantine/core";
import { ChevronDown, ChevronsUpDown, ChevronUp, ListFilter } from "lucide-react";
import { purple, slate, slate25, spacing } from "../tokens";
import { cycleSort } from "./sorting";
import { columnFlex, type SortSpec } from "./types";

// A grid's column headings (`DataGrid`): sorting, the measured minimum (KAN-1158), resizing and the
// filter sign (KAN-1204). Split from DataGrid.tsx along this seam (KAN-617).

/** A header cell's horizontal padding (`spacing.md` on each side). */
export const HEADER_PADDING_X = 28;
/** The room a heading's filter sign takes beside its text (16px and its 3px inset, KAN-1204). */
export const FILTER_SIGN_ROOM = 19;
/** A pinned heading's layer, above the headings that scroll under it (KAN-582). */
export const PINNED_HEADING_Z = 3;
/** A filter sign's layer: above its own heading's text, below every pinned heading, so the sign of
 * a column scrolled under a pinned one never covers it or takes its click (review of 5fd8fa1). */
export const FILTER_SIGN_Z = 1;
/** A heading's resize strip's layer (KAN-1297): above the next heading's filter sign, whose left
 * edge it overlaps by 3px, and below every pinned heading, so the strip of a column scrolled under
 * a pinned one never covers it or takes its pointer. A pinned heading's own strip lies inside that
 * heading's layer and stays above what scrolls under it. Was `z-index: 4` in datagrid.css. */
export const RESIZE_STRIP_Z = 2;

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

/** The grid's `headingFilters`, for the open heading editor alone (its only reader). */
export const HeadingFiltersContext = createContext<HeadingFilters | undefined>(undefined);

export const HeaderCell = memo(function HeaderCell({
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
  grow,
  minWidth,
  basis,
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
  /** A sized column that shares the spare width (`GridColumnMeta.grow`). */
  grow?: boolean;
  /** An unsized column's minimum: its heading's (KAN-578; its `minVar`, the floor until measured) or
   * its content's (KAN-946). */
  minWidth: string;
  /** What an unsized column starts from before the spare width is shared (`contentBasis`). */
  basis: string;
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
  // The heading is named by its label alone, never by its sign's name inside it.
  const labelId = useId();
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
      aria-labelledby={hasSign ? labelId : undefined}
      aria-sort={ariaSort}
      data-pinned-edge={pinnedEdge}
      data-filtered={filtered || undefined}
      className="dg-th"
      style={{
        position: pinned ? "sticky" : "relative",
        left: pinned === "left" ? (stickyLeft ?? 0) : undefined,
        right: pinned === "right" ? 0 : undefined,
        zIndex: pinned ? PINNED_HEADING_Z : undefined,
        width: width ?? "1%",
        flex: columnFlex(width, grow, basis),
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
      <span ref={headingRef} id={labelId} data-heading-label="" style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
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
      {onResize && <ResizeHandle basis={grow ? width : undefined} onResizeEnd={(resized) => onResize(columnId, resized)} />}
    </div>
  );
});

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
    // `closeOnEscape` off: the dropdown's own handler (below) closes the editor, once a popup inside it
    // (a day bound's calendar, KAN-1692) has left the key alone; Mantine's own would take both.
    <Popover opened={opened} onChange={setOpened} position="bottom-start" shadow="md" trapFocus returnFocus withinPortal closeOnEscape={false}>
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
            zIndex: FILTER_SIGN_Z,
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

/** `basis`: a growing column's own width (`meta.grow`). Its drag moves that width, never the grown
 * one on screen: stored, a screen's spare width would stay in the user's layout on every screen
 * (ADR-060; review of KAN-1204 PR 4a). */
function ResizeHandle({ basis, onResizeEnd }: { basis?: number; onResizeEnd: (width: number) => void }) {
  const onMouseDown = (event: React.MouseEvent<HTMLDivElement>) => {
    event.preventDefault();
    event.stopPropagation(); // never trigger the header's own sort click
    const headerEl = event.currentTarget.parentElement;
    const startWidth = basis ?? headerEl?.getBoundingClientRect().width ?? 120;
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
      style={{ zIndex: RESIZE_STRIP_Z }}
      aria-hidden="true"
      onMouseDown={onMouseDown}
      onClick={(e) => e.stopPropagation()} // a resize drag's own trailing click must not also toggle sort
    />
  );
}
