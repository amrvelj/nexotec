import { memo, useCallback, useContext, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Popover } from "@mantine/core";
import { useEscapeClosesPanel } from "../shell/escapeOwnership";
import { Columns3, GripVertical, Lock, Pin, PinOff, RotateCcw, Search } from "lucide-react";
import { purple, radius, slate, spacing, white } from "../tokens";
import { AutoLeftOutContext } from "./autoLeftOut";
import {
  applyColumnPreset,
  reorderColumn,
  hasOwnColumnChoice,
  resetColumnChoice,
  resetColumnLayout,
  toggleColumnVisibility,
  togglePinned,
  type ColumnLayoutState,
  type ColumnRegistryEntry,
} from "./columnLayout";

export interface ColumnPreset {
  label: string;
  /** Column ids visible when this preset is applied — everything else in
   * the registry is hidden, order unchanged. */
  visibleIds: string[];
}

export interface ColumnConfigPanelProps {
  registry: ColumnRegistryEntry[];
  layout: ColumnLayoutState;
  onLayoutChange: (layout: ColumnLayoutState) => void;
  presets?: ColumnPreset[];
  /** Every visible and accessible string of the panel. Required, with no
   * defaults: a ui-kit component never ships a user-visible string of its
   * own (KAN-110/KAN-181), so a caller without translations does not
   * compile (KAN-362). */
  labels: ColumnConfigPanelLabels;
}

export interface ColumnConfigPanelLabels {
  trigger: string;
  search: string;
  reset: string;
  presets: string;
  lockedTooltip: string;
  pin: string;
  unpin: string;
  moveUp: (columnLabel: string) => string;
  moveDown: (columnLabel: string) => string;
  /** A list with automatic columns (ADR-377 (6)): what the chooser says of them — «Automatisch:
   * so viele Spalten, wie auf den Bildschirm passen.», once the user switched one «Eigene Auswahl.
   * Die übrigen Spalten füllen weiter die freie Breite.» and «Wieder automatisch»; beside a column
   * the width leaves out now, unticked, «passt nicht» (Anto, 22.12.2026, KAN-1305). */
  automatic?: { auto: string; own: string; reset: string; leftOut: string };
}

/**
 * § Columns — the 320px non-modal side panel: search, show/hide, drag-
 * reorder, pin, group presets, reset. "Non-modal" — a `Popover`, not a
 * `Modal` — so the grid underneath stays interactive while this is open,
 * unlike ADR-059's Overlay (a different, full-screen contract for a
 * different job). Resize lives on the header's own edge-drag, not here —
 * see `HeaderCell`'s resize handle in DataGrid.tsx.
 */
export function ColumnConfigPanel({ registry, layout, onLayoutChange, presets, labels }: ColumnConfigPanelProps) {
  const L = labels;
  const [opened, setOpened] = useState(false);
  // KAN-605 — Escape closes this panel wherever focus is, and never the
  // Overlay a grid may sit in.
  const dropdownRef = useRef<HTMLDivElement>(null);
  const closePanel = useCallback(() => setOpened(false), []);
  useEscapeClosesPanel(opened, closePanel, dropdownRef);

  return (
    <Popover opened={opened} onChange={setOpened} width={320} position="bottom-end" shadow="md" withinPortal>
      <Popover.Target>
        <button
          type="button"
          onClick={() => setOpened((o) => !o)}
          aria-label={L.trigger}
          style={{
            width: 32,
            height: 32,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            border: "none",
            background: opened ? purple[0] : "none",
            borderRadius: radius.sm,
            color: opened ? purple[7] : slate[6],
            cursor: "pointer",
          }}
        >
          <Columns3 size={18} />
        </button>
      </Popover.Target>
      <Popover.Dropdown ref={dropdownRef} style={{ padding: 0 }}>
        <ColumnChooser registry={registry} layout={layout} onLayoutChange={onLayoutChange} presets={presets} labels={L} />
      </Popover.Dropdown>
    </Popover>
  );
}

export interface ColumnChooserProps {
  registry: ColumnRegistryEntry[];
  layout: ColumnLayoutState;
  onLayoutChange: (layout: ColumnLayoutState) => void;
  presets?: ColumnPreset[];
  labels: Omit<ColumnConfigPanelLabels, "trigger">;
  /** The height the column list may take before it scrolls (default 320 px). */
  listMaxHeight?: number;
}

/**
 * The chooser itself — search, presets, the columns to show, hide, pin and reorder, reset —
 * without a trigger of its own: `ColumnConfigPanel` opens it from the old action bar's icon,
 * the toolbar line's «Ansicht» menu holds it inline (ADR-377 (1); KAN-1204).
 */
export function ColumnChooser({ registry, layout, onLayoutChange, presets, labels: L, listMaxHeight = 320 }: ColumnChooserProps) {
  const [query, setQuery] = useState("");
  const [draggedId, setDraggedId] = useState<string | null>(null);
  const leftOutIds = useContext(AutoLeftOutContext);
  const byId = new Map(registry.map((c) => [c.id, c]));
  const visibleQuery = query.trim().toLowerCase();
  const orderedEntries = layout.order
    .map((id) => byId.get(id))
    .filter((entry): entry is ColumnRegistryEntry => Boolean(entry))
    .filter((entry) => !visibleQuery || entry.label.toLowerCase().includes(visibleQuery));

  // KAN-1132 — a row re-renders only when what it shows changes: toggling
  // one column re-rendered all ~48 rows (measured: 10–11 ms of a 41–46 ms
  // toggle in the Contacts render test). The rows' handlers are therefore
  // stable, reading the layout, the caller's callback and the dragged row
  // from a ref that the commit keeps current — an event always runs after
  // the commit that rendered its row.
  const latest = useRef({ layout, onLayoutChange, draggedId });
  useLayoutEffect(() => {
    latest.current = { layout, onLayoutChange, draggedId };
  });
  const rowActions = useMemo<ColumnPanelRowActions>(
    () => ({
      toggleVisible: (entry, leftOut) => {
        const { layout: current, onLayoutChange: change } = latest.current;
        change(toggleColumnVisibility(current, entry.id, Boolean(entry.locked), Boolean(entry.auto), leftOut));
      },
      togglePinned: (id) => {
        const { layout: current, onLayoutChange: change } = latest.current;
        change(togglePinned(current, id));
      },
      move: (id, direction) => {
        const { layout: current, onLayoutChange: change } = latest.current;
        const index = current.order.indexOf(id);
        const targetIndex = index + direction;
        if (targetIndex < 0 || targetIndex >= current.order.length) return;
        // Moving down means "insert before whatever is now two spots ahead";
        // moving up means "insert before the thing currently just above it".
        const beforeId = direction === -1 ? current.order[targetIndex] : (current.order[targetIndex + 1] ?? null);
        change(reorderColumn(current, id, beforeId));
      },
      dragStart: (id) => setDraggedId(id),
      drop: (targetId) => {
        const { layout: current, onLayoutChange: change, draggedId: dragged } = latest.current;
        if (dragged && dragged !== targetId) change(reorderColumn(current, dragged, targetId));
        setDraggedId(null);
      },
    }),
    []
  );

  return (
    <>
      <div style={{ padding: spacing.sm, borderBottom: `1px solid ${slate[2]}`, position: "relative" }}>
        <Search size={14} color={slate[4]} style={{ position: "absolute", left: 20, top: "50%", transform: "translateY(-50%)" }} />
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={L.search}
          style={{
            width: "100%",
            boxSizing: "border-box",
            padding: `${spacing.xs} ${spacing.xs} ${spacing.xs} 28px`,
            border: `1px solid ${slate[2]}`,
            borderRadius: radius.sm,
            fontSize: 13,
          }}
        />
      </div>

      {L.automatic && registry.some((c) => c.auto) && (
        <AutomaticNote own={hasOwnColumnChoice(registry, layout)} onReset={() => onLayoutChange(resetColumnChoice(registry, layout))} labels={L.automatic} />
      )}

      {presets && presets.length > 0 && (
        <div style={{ padding: spacing.sm, borderBottom: `1px solid ${slate[2]}`, display: "flex", flexWrap: "wrap", gap: spacing.xs }}>
          {presets.map((preset) => (
            <button
              key={preset.label}
              type="button"
              onClick={() => onLayoutChange(applyColumnPreset(registry, layout, preset.visibleIds))}
              style={{
                border: `1px solid ${slate[2]}`,
                borderRadius: radius.full,
                padding: `2px ${spacing.sm}`,
                fontSize: 12,
                background: white,
                cursor: "pointer",
                color: slate[6],
              }}
            >
              {preset.label}
            </button>
          ))}
        </div>
      )}

      <div role="list" style={{ maxHeight: listMaxHeight, overflowY: "auto", padding: spacing.xs }}>
        {orderedEntries.map((entry, index) => (
          <ColumnPanelRow
            key={entry.id}
            entry={entry}
            hidden={layout.hidden.includes(entry.id)}
            leftOut={Boolean(L.automatic && entry.auto && leftOutIds.has(entry.id))}
            pinned={layout.pinnedLeft.includes(entry.id)}
            first={index === 0}
            last={index === orderedEntries.length - 1}
            dragged={draggedId === entry.id}
            draggable={!visibleQuery}
            labels={L}
            actions={rowActions}
          />
        ))}
      </div>

      <div style={{ padding: spacing.sm, borderTop: `1px solid ${slate[2]}` }}>
        <button
          type="button"
          onClick={() => onLayoutChange(resetColumnLayout(registry))}
          style={{
            display: "flex",
            alignItems: "center",
            gap: spacing.xs,
            border: "none",
            background: "none",
            cursor: "pointer",
            color: slate[6],
            fontSize: 13,
          }}
        >
          <RotateCcw size={14} />
          {L.reset}
        </button>
      </div>
    </>
  );
}

interface ColumnPanelRowActions {
  toggleVisible: (entry: ColumnRegistryEntry, leftOut: boolean) => void;
  togglePinned: (id: string) => void;
  move: (id: string, direction: -1 | 1) => void;
  dragStart: (id: string) => void;
  drop: (targetId: string) => void;
}

/** One column's row in the panel: show/hide, pin, and reorder by drag or
 * by the two arrow buttons. Memoised (KAN-1132): its props are plain values
 * and the panel's stable `actions`, so a layout change re-renders only the
 * rows whose own state changed. */
const ColumnPanelRow = memo(function ColumnPanelRow({
  entry,
  hidden,
  leftOut,
  pinned,
  first,
  last,
  dragged,
  draggable,
  labels: L,
  actions,
}: {
  entry: ColumnRegistryEntry;
  hidden: boolean;
  /** Automatic, shown by default, but the width leaves it out now (KAN-1305). */
  leftOut: boolean;
  pinned: boolean;
  first: boolean;
  last: boolean;
  dragged: boolean;
  draggable: boolean;
  labels: Omit<ColumnConfigPanelLabels, "trigger">;
  actions: ColumnPanelRowActions;
}) {
  return (
    <div
      role="listitem"
      draggable={draggable}
      onDragStart={() => actions.dragStart(entry.id)}
      onDragOver={(e) => e.preventDefault()}
      onDrop={(e) => {
        e.preventDefault();
        actions.drop(entry.id);
      }}
      style={{
        display: "flex",
        alignItems: "center",
        gap: spacing.xs,
        padding: `${spacing.xs} ${spacing.sm}`,
        borderRadius: radius.sm,
        opacity: dragged ? 0.4 : 1,
      }}
    >
      <span style={{ color: slate[3], cursor: draggable ? "grab" : "default", display: "flex" }} aria-hidden="true">
        <GripVertical size={14} />
      </span>

      <label style={{ display: "flex", alignItems: "center", gap: spacing.xs, flex: 1, minWidth: 0, fontSize: 13, color: slate[7] }}>
        <input type="checkbox" checked={!hidden && !leftOut} disabled={entry.locked} onChange={() => actions.toggleVisible(entry, leftOut)} />
        <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{entry.label}</span>
        {leftOut && L.automatic && (
          <span data-left-out style={{ flexShrink: 0, fontSize: 11, color: slate[4], whiteSpace: "nowrap" }}>
            {L.automatic.leftOut}
          </span>
        )}
        {entry.locked && (
          <span title={L.lockedTooltip} aria-label={L.lockedTooltip} style={{ display: "flex", color: slate[4] }}>
            <Lock size={14} />
          </span>
        )}
      </label>

      <button
        type="button"
        onClick={() => actions.togglePinned(entry.id)}
        aria-label={pinned ? L.unpin : L.pin}
        aria-pressed={pinned}
        disabled={entry.locked}
        style={{
          border: "none",
          background: "none",
          cursor: entry.locked ? "default" : "pointer",
          color: pinned ? purple[6] : slate[3],
          display: "flex",
          opacity: entry.locked ? 0.3 : 1,
        }}
      >
        {pinned ? <PinOff size={14} /> : <Pin size={14} />}
      </button>

      {/* Keyboard/no-drag fallback for reorder — the grip handle
          above needs a pointer; these two never do. */}
      <div style={{ display: "flex", flexDirection: "column" }}>
        <button
          type="button"
          onClick={() => actions.move(entry.id, -1)}
          disabled={first}
          aria-label={L.moveUp(entry.label)}
          style={{ border: "none", background: "none", cursor: "pointer", color: slate[4], lineHeight: 0.6, fontSize: 10 }}
        >
          ▲
        </button>
        <button
          type="button"
          onClick={() => actions.move(entry.id, 1)}
          disabled={last}
          aria-label={L.moveDown(entry.label)}
          style={{ border: "none", background: "none", cursor: "pointer", color: slate[4], lineHeight: 0.6, fontSize: 10 }}
        >
          ▼
        </button>
      </div>
    </div>
  );
});

/** The automatic columns' line (ADR-377 (6), the drawing's «Ansicht»): what is shown and, once the
 * user switched a column, «Wieder automatisch» to drop that choice. */
function AutomaticNote({ own, onReset, labels: L }: { own: boolean; onReset: () => void; labels: NonNullable<ColumnConfigPanelLabels["automatic"]> }) {
  return (
    <div
      data-column-choice={own ? "own" : "auto"}
      style={{ display: "flex", alignItems: "baseline", gap: spacing.sm, padding: spacing.sm, borderBottom: `1px solid ${slate[2]}`, fontSize: 12.5, color: slate[6] }}
    >
      <span style={{ flex: "1 1 auto" }}>{own ? L.own : L.auto}</span>
      {own && (
        <button
          type="button"
          onClick={onReset}
          style={{ border: 0, background: "transparent", padding: 0, cursor: "pointer", color: purple[7], fontWeight: 600, fontSize: 12.5, whiteSpace: "nowrap" }}
        >
          {L.reset}
        </button>
      )}
    </div>
  );
}
