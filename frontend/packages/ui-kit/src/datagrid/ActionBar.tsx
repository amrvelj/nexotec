import { forwardRef, useEffect, useRef, type ButtonHTMLAttributes, type KeyboardEvent, type ReactNode } from "react";
import { Rows3, RefreshCw, Search } from "lucide-react";
import { Tooltip } from "@mantine/core";
import { purple, radius, slate, spacing, white } from "../tokens";
import { drawnDensity, type Density } from "./types";
import { escapeBelongsToAPopupInside } from "../shell/escapeOwnership";

export interface ActionBarProps {
  searchValue: string;
  onSearchChange: (value: string) => void;
  /** The screen's own search hint, translated — "Search contacts…". */
  searchPlaceholder: string;
  density: Density;
  onDensityChange: (density: Density) => void;
  onRefresh: () => void;
  refreshing?: boolean;
  /** Zone 3 — a `<FilterButton>` instance, when the screen has structured
   * filters to back it. Rendered between search and the right cluster. */
  filterSlot?: ReactNode;
  /** § The Action Bar: "the right cluster is Density, Columns, Export,
   * Refresh — identical in all nine modules." `columnsSlot` (typically a
   * `<ColumnConfigPanel>`) and `exportSlot` are rendered in that fixed
   * position; `extraActions` is for anything genuinely screen-specific
   * that doesn't have a named slot yet, appended just before Refresh. */
  columnsSlot?: ReactNode;
  exportSlot?: ReactNode;
  extraActions?: ReactNode;
  /** KAN-1101 — the grid's selection, on a screen whose grid selects rows.
   * § Keyboard's Esc chain closes an open popup (menu, dropdown, panel)
   * first, then runs clear search → clear selection → close dialog:
   * Escape in the search box clears a typed search first; on an empty
   * search it clears the selection next, and only then is it left to
   * whatever encloses the grid. The selection step holds
   * wherever focus is in the bar (its density, refresh and panel buttons
   * too), never for an Escape that closes a popup opened from the bar. */
  selection?: { count: number; onClear: () => void };
  labels: ActionBarLabels;
}

/** The bar's own strings (density cycle, refresh), translated by the
 * caller — the kit ships no English of its own (KAN-364), so `tsc` refuses
 * a caller that passes none. */
export interface ActionBarLabels {
  density: Record<Density, string>;
  /** The density button's tooltip, given the current density's name. */
  densityTooltip: (label: string) => string;
  densityAriaLabel: string;
  /** The refresh button's tooltip and accessible name. */
  refresh: string;
}

// Two heights, rows one line at both (ADR-377 (6)): a stored `comfortable` reads as `default`.
const DENSITY_ORDER: Density[] = ["compact", "default"];
// KAN-420: the icon-only buttons name themselves on keyboard focus too.
const TOOLTIP_EVENTS = { hover: true, focus: true, touch: false };

/**
 * § The Action Bar. "Every overview screen in every module has exactly
 * this bar, in exactly this order." Saved views (zone 2) still aren't
 * implemented — no screen has a backing saved-views capability — so this
 * ships zones 1, 3, and 4; zone 3 (`filterSlot`) is only rendered when the
 * caller passes it, for screens without structured filters yet.
 */
export function ActionBar({
  searchValue,
  onSearchChange,
  searchPlaceholder,
  density,
  onDensityChange,
  onRefresh,
  refreshing,
  filterSlot,
  columnsSlot,
  exportSlot,
  extraActions,
  selection,
  labels,
}: ActionBarProps) {
  const L = labels;
  const searchRef = useRef<HTMLInputElement>(null);

  // "Auto-focused on page load" (§ Action Bar, Zone 1).
  useEffect(() => {
    searchRef.current?.focus();
  }, []);

  const cycleDensity = () => {
    const index = DENSITY_ORDER.indexOf(drawnDensity(density));
    onDensityChange(DENSITY_ORDER[(index + 1) % DENSITY_ORDER.length]);
  };

  // KAN-1101 — the selection step of the Esc chain, for an Escape from any
  // control of the bar (the search box's own clear runs first and claims
  // the key). Portaled popups (a panel's dropdown, a menu) are not inside
  // the bar's DOM, and an Escape on the trigger of a popup still open is
  // that popup's (`escapeBelongsToAPopupInside`): both are left alone.
  const onBarKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key !== "Escape" || e.nativeEvent.isComposing || e.isDefaultPrevented()) return;
    if (!selection || selection.count === 0) return;
    if (!e.currentTarget.contains(e.target as Node) || escapeBelongsToAPopupInside(e.target, e.currentTarget)) return;
    // A text field a slot puts in the bar keeps its own Escape (the search box's is handled above).
    const target = e.target as HTMLElement;
    if (target !== searchRef.current && target.closest("textarea, select, [contenteditable='true'], input:not([type='checkbox'])")) return;
    e.preventDefault();
    selection.onClear();
  };

  return (
    <div
      onKeyDown={onBarKeyDown}
      style={{
        height: 56,
        display: "flex",
        alignItems: "center",
        gap: spacing.sm,
        padding: `0 ${spacing.md}`,
        backgroundColor: white,
        border: `1px solid ${slate[2]}`,
        borderRadius: radius.lg,
        marginBottom: spacing.md,
      }}
    >
      <div style={{ flex: 1, position: "relative" }}>
        <Search size={16} color={slate[4]} style={{ position: "absolute", left: 10, top: "50%", transform: "translateY(-50%)" }} />
        <input
          ref={searchRef}
          data-shortcut="search"
          value={searchValue}
          onChange={(e) => onSearchChange(e.target.value)}
          onKeyDown={(e) => {
            // Escape clears a typed search and takes the keypress for itself,
            // so an overlay around the grid stays open (KAN-605); on an empty
            // search it clears the grid's selection next (KAN-1101, § Keyboard's
            // Esc chain); with neither, it is left to whatever encloses the grid.
            if (e.key !== "Escape" || e.nativeEvent.isComposing) return;
            if (searchValue !== "") {
              e.preventDefault();
              onSearchChange("");
            }
          }}
          placeholder={searchPlaceholder}
          style={{
            width: "100%",
            height: 36,
            padding: `0 ${spacing.sm} 0 34px`,
            border: `1px solid ${slate[3]}`,
            borderRadius: radius.md,
            fontSize: 14,
            outline: "none",
          }}
        />
      </div>

      {filterSlot}

      <div style={{ display: "flex", alignItems: "center", gap: spacing.xs }}>
        <Tooltip label={L.densityTooltip(L.density[drawnDensity(density)])} events={TOOLTIP_EVENTS}>
          <IconButton onClick={cycleDensity} aria-label={L.densityAriaLabel}>
            <Rows3 size={18} />
          </IconButton>
        </Tooltip>
        {columnsSlot}
        {exportSlot}
        {extraActions}
        <Tooltip label={L.refresh} events={TOOLTIP_EVENTS}>
          <IconButton onClick={onRefresh} aria-label={L.refresh}>
            <RefreshCw size={18} style={refreshing ? { opacity: 0.5 } : undefined} />
          </IconButton>
        </Tooltip>
      </div>
    </div>
  );
}

/**
 * KAN-420: Mantine's `Tooltip` clones its child with a `ref` and its own
 * mouse and focus handlers, so the button forwards the ref and passes on
 * every prop it is given — dropping them left the tooltips without an
 * anchor, never shown. The hover colour composes with Tooltip's handlers.
 */
const IconButton = forwardRef<HTMLButtonElement, ButtonHTMLAttributes<HTMLButtonElement> & { "aria-label": string }>(
  function IconButton({ children, style, onMouseEnter, onMouseLeave, ...rest }, ref) {
    return (
      <button
        ref={ref}
        type="button"
        {...rest}
        style={{
          width: 32,
          height: 32,
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          border: "none",
          background: "none",
          borderRadius: radius.sm,
          color: slate[6],
          cursor: "pointer",
          ...style,
        }}
        onMouseEnter={(e) => {
          e.currentTarget.style.backgroundColor = purple[0];
          onMouseEnter?.(e);
        }}
        onMouseLeave={(e) => {
          e.currentTarget.style.backgroundColor = "transparent";
          onMouseLeave?.(e);
        }}
      >
        {children}
      </button>
    );
  },
);
