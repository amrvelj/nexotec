import type { ColumnDef } from "@tanstack/react-table";
import type { ReactNode } from "react";
import type { FilterFieldOption, FilterFieldType } from "./filterPredicate";

export type SortDirection = "asc" | "desc";

export interface SortSpec {
  field: string;
  direction: SortDirection;
}

/** The row height, persisted per user globally (FR-UI-03). Rows are one line at both heights
 * (ADR-377 (6); KAN-1204 PR 4a): `compact` and `default` («Kompakt», «Luftig»). A stored
 * `comfortable`, from before, is drawn as `default` (`drawnDensity`). */
export type Density = "compact" | "default" | "comfortable";

/** The height a stored density is drawn at: `comfortable` as `default` (ADR-377 (6)). */
export function drawnDensity(density: Density): "compact" | "default" {
  return density === "compact" ? "compact" : "default";
}

/** A column's flex: a fixed width stays as it is; with `grow` it shares the spare width from that
 * width up; an unsized column shares it from what its content needs (`contentBasis`, KAN-946). */
export function columnFlex(width: number | undefined, grow: boolean | undefined, basis: string): string {
  if (!width) return `1 1 ${basis}`;
  return grow ? `1 1 ${width}px` : `0 0 ${width}px`;
}

export const ROW_HEIGHT: Record<Density, number> = {
  compact: 32,
  default: 40,
  comfortable: 40,
};

export interface GridColumnMeta<T> {
  /** API field name this column sorts by (must be in the entity's
   * server-side sort allow-list). Omit for a non-sortable column. A grid
   * that sorts in the browser (`sortRowsInBrowser`, KAN-516) names the
   * field here too and gives the row's value in `sortValue`. */
  sortField?: string;
  /** For a grid sorted in the browser only (`sortRowsInBrowser`): the
   * row's value for `sortField` — text, a number or a boolean, never the
   * rendered cell. Ignored by a grid its server sorts. */
  sortValue?: (row: T) => string | number | boolean | null | undefined;
  pinned?: "left" | "right";
  mono?: boolean;
  align?: "left" | "right";
  /** The column appears by itself as the width allows, by this rank (1 first; ADR-377 (6)):
   * shown by default while it fits, never pushing the frozen or fixed columns out; the user's
   * own on/off choice lies on top: `ColumnLayoutState.hidden` switches it off, and
   * `ColumnLayoutState.shown` pins it on whatever the width (a tick pins it on; ADR-397 (9)). */
  auto?: number;
  /** With `width`: the column grows from that width to share the spare width with the other
   * growing and unsized columns, so no empty band is left at the right (ADR-377 (6)); a fixed
   * column never grows. Typically the name column. */
  grow?: boolean;
  /** Pixel width for an ordinary (non-pinned-synthetic) column — set by a
   * user's own resize drag via `ColumnLayoutState.widths`, applied by
   * `DataGrid` on top of whatever a column def declares here at design
   * time. Omit for a column as wide as its content that shares
   * the spare width (`useContentWidths`, KAN-946). */
  width?: number;
  /** An unsized column's minimum, in characters of its cell font (KAN-1178):
   * an identifier that must never be cut — a VIN is 17 — names its length
   * here and its column starts wide enough for it, whatever its heading.
   * A user's own width (`ColumnLayoutState.widths`) still wins. */
  fitChars?: number;
  /** A second fact beside the primary cell content, on the same line as «Primary · secondary»
   * at both heights (§ Composite cells; ADR-377 (6): rows are one line). */
  secondary?: (row: T) => ReactNode;
  /** Plain-string display name for `ColumnChooser`'s row (`header` can
   * be a render function, unusable as list text). Falls back to the
   * column's own `id` when omitted. */
  columnLabel?: string;
  /** § ADR-060 — every persisted field is a column; this is the
   * "documented visible subset" flag. Defaults to `true` so every column
   * def written before this existed keeps behaving exactly as it did. */
  defaultVisible?: boolean;
  /** An identifying, primary, or action column — cannot be hidden via
   * `ColumnChooser`, and is re-asserted visible against a stale saved
   * layout (`resolveColumnLayout`). */
  locked?: boolean;
  /** § ADR-058 — "a view is a named set of filters, sorts and columns";
   * they cannot be two hand-maintained lists. A column that declares this
   * becomes a filter field, derived from the column registry by
   * `deriveFilterFields` — never a second, separate list that drifts the
   * moment a column is added. Omit for a column the backing list endpoint
   * cannot filter on. */
  filter?: {
    type: FilterFieldType;
    /** API query parameter this predicate maps to. Defaults to the column
     * id. The stored predicate's `fieldId` stays the column id regardless,
     * so a saved view / pasted URL survives a param rename. */
    param?: string;
    /** Required for `type: "select"` — every legal value, translated. */
    options?: FilterFieldOption[];
    /** Restrict the offered conditions to this subset of the type's full
     * set (`CONDITIONS_BY_TYPE`). Use it to stop offering a predicate the
     * API cannot honour, rather than accepting it and dropping it
     * silently. Omit to offer every condition for the type. */
    conditions?: string[];
  };
  /** Plain-text value of this column for a row, for CSV export / print —
   * `cell` returns a `ReactNode` (a badge, a link), unusable as file text.
   * A column with no `exportValue` contributes an empty cell to the
   * export. */
  exportValue?: (row: T) => string | number | null | undefined;
}

/**
 * A row's own link (`rowHref`) is a `position: absolute` sibling BEHIND
 * cell content (`.dg-row-link` in datagrid.css) — never a wrapping `<a>`,
 * which would make a real link rendered inside a cell invalid nested HTML.
 * A pinned cell paints above it (`position: sticky`); a click there that is
 * not on one of the cell's own controls is handed to the row link by the
 * row (KAN-946), so the identifier cell opens the record too. An UNPINNED cell's own
 * `cell` renderer that needs a real link/button to win over the row click
 * (§ The Data Grid: "a link inside a cell wins over the row click") must
 * add this class to that element — it opts the element into the same
 * "positioned" paint layer as the row link, and DOM order (the cell renders
 * after the link) puts it on top. Nothing renders it automatically, since
 * DataGrid doesn't control what a caller's `cell` renderer returns.
 */
export const DG_CELL_LINK_CLASS = "dg-cell-link";

export type GridColumnDef<T> = ColumnDef<T, unknown> & { meta?: GridColumnMeta<T> };

export interface EmptyStateConfig {
  icon: ReactNode;
  title: string;
  description: string;
  action?: ReactNode;
}
