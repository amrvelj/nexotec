/**
 * § Columns (ADR-060): "every persisted field is available as a grid
 * column. A documented subset is visible by default. A field that is
 * stored and cannot be put on screen is a defect." This module is the
 * pure state layer underneath `ColumnChooser` and `DataGrid`'s own
 * column rendering — deliberately free of React so it stays testable
 * without a DOM (this package has no jsdom/testing-library dependency),
 * and reusable as-is by PR-6's `useGridPreferences` once persistence is
 * wired in.
 */

import type { GridColumnDef, GridColumnMeta } from "./types";

export interface ColumnRegistryEntry {
  id: string;
  /** Plain-string display name for the panel's row — `header` on a
   * `GridColumnDef` can be a render function, which isn't usable as list
   * text. Falls back to `id` for a column a caller didn't bother naming
   * (visible in the panel as a slightly ugly identifier — a nudge to add
   * a real label, not a crash). */
  label: string;
  defaultVisible: boolean;
  /** Cannot be hidden — an identifying, primary, or action column.
   * Re-asserted visible by `resolveColumnLayout` even against a stale
   * saved layout that predates the column becoming locked. */
  locked?: boolean;
  /** Appears by itself as the width allows (`GridColumnMeta.auto`, ADR-377 (6)): visible by
   * default, drawn only while it fits; the user's switching it off or on lies on top. */
  auto?: boolean;
}

export interface ColumnLayoutState {
  /** Every known column id, in display order — visible and hidden alike,
   * so re-showing a hidden column restores it to its old position. */
  order: string[];
  hidden: string[];
  /** Column id -> pixel width override. Absent entries use the column's
   * own default sizing. */
  widths: Record<string, number>;
  /** Columns the USER has pinned left, on top of whatever a column's own
   * `GridColumnMeta.pinned` already declares at design time. */
  pinnedLeft: string[];
  /** Automatic columns the user switched on (Anto, 22.12.2026, KAN-1204 PR 4b): drawn always,
   * the width no longer deciding for them («A column the user switches on or off stays so»). A
   * layout saved before has none. */
  shown?: string[];
}

export interface ResolvedColumnLayout {
  /** Visible column ids, in effective order. */
  visibleOrder: string[];
  hiddenIds: Set<string>;
  widths: Record<string, number>;
  pinnedLeftIds: Set<string>;
}

export function defaultColumnLayout(registry: ColumnRegistryEntry[]): ColumnLayoutState {
  return {
    order: registry.map((c) => c.id),
    hidden: [...defaultHidden(registry)],
    widths: {},
    pinnedLeft: [],
  };
}

/**
 * Reconciles a possibly-stale saved layout against the column registry a
 * screen ships TODAY — a column removed from the registry since the
 * layout was saved is dropped silently (nothing to show), a column added
 * since is appended at the end (never inserted mid-order, which would be
 * guessing where the user would have wanted it), and a locked column is
 * always forced visible regardless of what a stale `hidden` list says.
 */
export function resolveColumnLayout(registry: ColumnRegistryEntry[], layout: ColumnLayoutState): ResolvedColumnLayout {
  const knownIds = new Set(registry.map((c) => c.id));
  const lockedIds = new Set(registry.filter((c) => c.locked).map((c) => c.id));

  const orderedKnown = layout.order.filter((id) => knownIds.has(id));
  const missing = registry.map((c) => c.id).filter((id) => !orderedKnown.includes(id));
  const fullOrder = [...orderedKnown, ...missing];

  const hiddenIds = new Set(layout.hidden.filter((id) => knownIds.has(id) && !lockedIds.has(id)));
  const visibleOrder = fullOrder.filter((id) => !hiddenIds.has(id));

  return {
    visibleOrder,
    hiddenIds,
    widths: layout.widths,
    pinnedLeftIds: new Set(layout.pinnedLeft.filter((id) => knownIds.has(id))),
  };
}

/** Switches a column off or on. An automatic column switched on is pinned on (`shown`): the
 * user's choice stays so, whatever the width (Anto, 22.12.2026); switched off, it leaves `shown`.
 * `leftOut`: the width leaves this automatic column out now, so «Ansicht» shows it unticked and
 * a tick pins it on (Anto, 22.12.2026, KAN-1305). */
export function toggleColumnVisibility(
  layout: ColumnLayoutState,
  id: string,
  locked: boolean,
  auto = false,
  leftOut = false,
): ColumnLayoutState {
  if (locked) return layout; // a locked column ignores a hide request outright
  const inHidden = layout.hidden.includes(id);
  const switchingOn = inHidden || (auto && leftOut);
  const shown = (layout.shown ?? []).filter((s) => s !== id);
  return {
    ...layout,
    hidden: inHidden ? layout.hidden.filter((h) => h !== id) : switchingOn ? layout.hidden : [...layout.hidden, id],
    ...(auto || layout.shown ? { shown: switchingOn && auto ? [...shown, id] : shown } : {}),
  };
}

/** A column preset applied: the columns it names shown, every other one hidden (locked ones
 * never); the automatic columns it names are pinned on, earlier pins dropped (KAN-1305). */
export function applyColumnPreset(registry: ColumnRegistryEntry[], layout: ColumnLayoutState, visibleIds: string[]): ColumnLayoutState {
  const named = new Set(visibleIds);
  const pins = registry.filter((c) => c.auto && named.has(c.id)).map((c) => c.id);
  return {
    ...layout,
    hidden: registry.filter((c) => !named.has(c.id) && !c.locked).map((c) => c.id),
    ...(pins.length > 0 || layout.shown ? { shown: pins } : {}),
  };
}

/** «Alle» (FR-UI-02, KAN-946): every column shown, the automatic ones whatever the width. */
export function showAllColumns(registry: ColumnRegistryEntry[], layout: ColumnLayoutState): ColumnLayoutState {
  return applyColumnPreset(registry, layout, registry.map((c) => c.id));
}

/** «Keine»: the locked columns only. A grid that locks none keeps the first column in the user's order: a
 * grid without columns would show rows nobody can read. */
export function hideAllColumns(registry: ColumnRegistryEntry[], layout: ColumnLayoutState): ColumnLayoutState {
  const kept = registry.some((c) => c.locked) ? [] : resolveColumnLayout(registry, { ...layout, hidden: [] }).visibleOrder.slice(0, 1);
  return applyColumnPreset(registry, layout, kept);
}

/** Moves `id` to sit immediately before `beforeId` (or to the end when
 * `beforeId` is null) — used by the panel's drag-reorder. */
export function reorderColumn(layout: ColumnLayoutState, id: string, beforeId: string | null): ColumnLayoutState {
  const withoutMoved = layout.order.filter((existing) => existing !== id);
  const insertAt = beforeId === null ? withoutMoved.length : withoutMoved.indexOf(beforeId);
  const targetIndex = insertAt === -1 ? withoutMoved.length : insertAt;
  return {
    ...layout,
    order: [...withoutMoved.slice(0, targetIndex), id, ...withoutMoved.slice(targetIndex)],
  };
}

export function resizeColumn(layout: ColumnLayoutState, id: string, width: number): ColumnLayoutState {
  return { ...layout, widths: { ...layout.widths, [id]: Math.max(60, Math.round(width)) } };
}

export function togglePinned(layout: ColumnLayoutState, id: string): ColumnLayoutState {
  const isPinned = layout.pinnedLeft.includes(id);
  return {
    ...layout,
    pinnedLeft: isPinned ? layout.pinnedLeft.filter((p) => p !== id) : [...layout.pinnedLeft, id],
  };
}

export function resetColumnLayout(registry: ColumnRegistryEntry[]): ColumnLayoutState {
  return defaultColumnLayout(registry);
}

/** The columns hidden by default: neither visible by default nor automatic (an automatic column
 * is shown by default while it fits, whatever `defaultVisible` says; review of KAN-1204 PR 4b). */
function defaultHidden(registry: ColumnRegistryEntry[]): Set<string> {
  return new Set(registry.filter((c) => !c.defaultVisible && !c.auto).map((c) => c.id));
}

/** Whether the user's own choice lies on top of the automatic columns (ADR-377 (6)): a column
 * switched off that shows by default, or on that does not. Locked columns never count. */
export function hasOwnColumnChoice(registry: ColumnRegistryEntry[], layout: ColumnLayoutState): boolean {
  const known = new Set(registry.filter((c) => !c.locked).map((c) => c.id));
  const own = new Set(layout.hidden.filter((id) => known.has(id)));
  const base = defaultHidden(registry);
  const pinned = (layout.shown ?? []).some((id) => known.has(id));
  return pinned || own.size !== base.size || [...own].some((id) => !base.has(id));
}

/** «Wieder automatisch», and the preset «Standard» (KAN-946): the columns shown and hidden as by default again, the automatic ones no
 * longer pinned on; order, widths and pins kept — only the user's on/off choice goes (ADR-377 (6)). */
export function resetColumnChoice(registry: ColumnRegistryEntry[], layout: ColumnLayoutState): ColumnLayoutState {
  return { ...layout, hidden: [...defaultHidden(registry)], shown: [] };
}

/** One column as `fitAutoColumns` weighs it: its width (a sized one's, else an unsized one's
 * minimum, its `fitChars` included) and, for an automatic column, its rank (1 first). */
export interface FitColumn {
  id: string;
  width: number;
  auto?: number;
}

/**
 * The automatic columns that do not fit (ADR-377 (6), the drawing's `autoAt`): every other column
 * is drawn; the automatic ones join by rank while the columns so far still fit in `available`
 * pixels, and once one does not fit, it and every later-ranked one stay out (no column skips the
 * queue). `available` unknown (no layout yet): none is left out.
 */
export function fitAutoColumns(columns: FitColumn[], available: number | null): Set<string> {
  const out = new Set<string>();
  if (available === null) return out;
  let used = columns.filter((c) => c.auto === undefined).reduce((sum, c) => sum + c.width, 0);
  const autos = columns.filter((c) => c.auto !== undefined).sort((a, b) => (a.auto ?? 0) - (b.auto ?? 0));
  let full = false;
  for (const c of autos) {
    if (!full && used + c.width <= available) used += c.width;
    else {
      full = true;
      out.add(c.id);
    }
  }
  return out;
}

/** A column's id as the grid keys it. */
export function columnIdOf<T>(column: GridColumnDef<T>): string {
  return String(column.id ?? ("accessorKey" in column ? column.accessorKey : ""));
}

/** The registry a list's columns make (ADR-060): label, default visibility, locked, automatic —
 * what `DataGrid`, the column chooser and the preference record share. */
export function registryFromColumns<T>(columns: GridColumnDef<T>[]): ColumnRegistryEntry[] {
  return columns.map((c) => {
    const meta = c.meta as GridColumnMeta<T> | undefined;
    const id = columnIdOf(c);
    return {
      id,
      label: meta?.columnLabel ?? (typeof c.header === "string" ? c.header : id),
      defaultVisible: meta?.defaultVisible ?? true,
      locked: meta?.locked,
      ...(meta?.auto !== undefined ? { auto: true } : {}),
    };
  });
}
