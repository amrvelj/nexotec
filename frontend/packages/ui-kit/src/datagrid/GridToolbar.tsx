import { forwardRef, useCallback, useEffect, useRef, useState, type ButtonHTMLAttributes, type KeyboardEvent, type ReactNode } from "react";
import { Popover, Tooltip } from "@mantine/core";
import { ListFilter, RefreshCw, Search, SlidersHorizontal } from "lucide-react";
import { focusRing, purple, radius, slate, spacing, typography, white } from "../tokens";
import { formatNumber } from "../format/swissNumber";
import { escapeBelongsToAPopupInside, useEscapeClosesPanel } from "../shell/escapeOwnership";
import { ColumnChooser, type ColumnChooserProps } from "./ColumnConfigPanel";
import type { Density } from "./types";

/** One tab of the toolbar line (ADR-377 (1)): a module's standard view, then the user's own. */
export interface GridToolbarView {
  id: string;
  /** The view's name, in the user's language (a standard view's) or as the user typed it. */
  label: string;
  /** The records the view shows, when the caller knows it; `null` or omitted shows no count. */
  count?: number | null;
  /** The count is a lower bound (the list's count threshold): shown as «≥ 10'000». */
  countIsEstimate?: boolean;
}

/** A switch the page itself puts in «Ansicht» (ADR-377 (1): «the key figures of Stock»). */
export interface GridToolbarSwitch {
  id: string;
  label: string;
  /** One line under the label saying what the switch shows. */
  hint?: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
}

export interface GridToolbarProps {
  /** The tabs, in order. Empty: the line has no tabs (a list without views). */
  views: GridToolbarView[];
  /** The tab shown as current; `null` when the grid shows no view (a link's own filters). */
  activeViewId: string | null;
  onSelectView: (id: string) => void;

  searchValue: string;
  onSearchChange: (value: string) => void;
  /** The screen's own search hint, translated — «Suchen: Nummer, Modell, VIN …». */
  searchPlaceholder: string;

  /** «Filter» with the count of filters set. Its popover holds `panel` (UIR-01 PR 3: the list of
   * fields that opens the one filter editor). Omitted: the grid has no filters. */
  filter?: { count: number; panel: ReactNode };

  /** «Ansicht»: the page's own switches first, then the row height, then the column chooser
   * (omitted: the grid has none). */
  switches?: GridToolbarSwitch[];
  density: Density;
  onDensityChange: (density: Density) => void;
  columns?: Omit<ColumnChooserProps, "labels" | "listMaxHeight">;

  /** Export, at the right end of the line before refresh — the caller's own control. */
  exportSlot?: ReactNode;
  onRefresh: () => void;
  refreshing?: boolean;

  /** As the old action bar (KAN-1101): Escape on an empty search clears the grid's selection. */
  selection?: { count: number; onClear: () => void };
  labels: GridToolbarLabels;
}

/** Every string the toolbar shows or announces, translated by the caller — the kit ships no
 * text of its own (KAN-364), so `tsc` refuses a caller that passes none. */
export interface GridToolbarLabels {
  /** The tabs' group's accessible name — «Ansichten». */
  views: string;
  /** A tab read out with its count — «Alle, 30». */
  viewWithCount: (label: string, count: string) => string;
  filter: string;
  /** «Filter» read out with its count — «Filter, 2 gesetzt». */
  filterWithCount: (count: number) => string;
  /** The menu's button — «Ansicht». */
  view: string;
  rowHeight: string;
  compact: string;
  roomy: string;
  columns: string;
  refresh: string;
  columnChooser: ColumnChooserProps["labels"];
}

// KAN-420: an icon-only button names itself on keyboard focus too.
const TOOLTIP_EVENTS = { hover: true, focus: true, touch: false };

/**
 * The toolbar line of a list (ADR-377 (1); UI/UX Specification, «The Action Bar», amended
 * 15.12.2026; KAN-1204, UIR-01 PR 2), drawn first on the grid's own card (`DataGrid`'s
 * `toolbar`): the views as text tabs with their counts, the search field, «Filter» with the
 * count of filters set, the menu «Ansicht», then export and refresh at the right end. It
 * replaces the old action bar (`ActionBar`), its view control and its density and columns
 * icons; the lists move onto it in UIR-02 to UIR-04, and `ActionBar` goes with the last.
 *
 * Row height offers compact and roomy: rows are one line at both (ADR-377 (6)), so roomy is the
 * `default` height and a stored `comfortable` reads as roomy. A user's own views are tabs after
 * the standard ones; saving, deleting or starring one is not on this line until KAN-1284 rules
 * where they go (ADR-396 (4)). «Spalten» is the whole column chooser (ADR-396 (3)).
 */
export function GridToolbar({
  views,
  activeViewId,
  onSelectView,
  searchValue,
  onSearchChange,
  searchPlaceholder,
  filter,
  switches,
  density,
  onDensityChange,
  columns,
  exportSlot,
  onRefresh,
  refreshing,
  selection,
  labels: L,
}: GridToolbarProps) {
  const searchRef = useRef<HTMLInputElement>(null);
  // The search box, not the bare field inside it, wears the focus ring (as the prototype's
  // `.gsearch:focus-within`): white while focused, the kit's ring around the whole box.
  const [searchFocused, setSearchFocused] = useState(false);
  // "Auto-focused on page load" (§ Action Bar, Zone 1).
  useEffect(() => {
    searchRef.current?.focus();
  }, []);

  // KAN-1101 — the selection step of the Esc chain, as the old action bar has it: for an Escape
  // from any control of the line, never one that closes a popup opened from it.
  const onLineKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key !== "Escape" || e.nativeEvent.isComposing || e.isDefaultPrevented()) return;
    if (!selection || selection.count === 0) return;
    if (!e.currentTarget.contains(e.target as Node) || escapeBelongsToAPopupInside(e.target, e.currentTarget)) return;
    const target = e.target as HTMLElement;
    if (target !== searchRef.current && target.closest("textarea, select, [contenteditable='true'], input:not([type='checkbox'])")) return;
    e.preventDefault();
    selection.onClear();
  };

  return (
    <div
      data-grid-toolbar=""
      onKeyDown={onLineKeyDown}
      style={{
        display: "flex",
        flexWrap: "wrap",
        alignItems: "center",
        columnGap: 6,
        minHeight: 40,
        boxSizing: "border-box",
        padding: `0 ${spacing.sm} 0 12px`,
        borderBottom: `1px solid ${slate[2]}`,
        backgroundColor: white,
      }}
    >
      <div role="group" aria-label={L.views} style={{ display: "flex", flexWrap: "wrap", flex: "1 1 auto", minWidth: 0 }}>
        {views.map((view) => (
          <ViewTab key={view.id} view={view} active={view.id === activeViewId} onSelect={() => onSelectView(view.id)} labels={L} />
        ))}
      </div>

      {/* The search and the controls after it are one cluster at the right end: on a narrow
          window it wraps under the tabs as a whole, never splitting the search from «Filter». */}
      <div style={{ display: "flex", alignItems: "center", gap: 6, flex: "0 1 auto", marginLeft: "auto", minWidth: 0, minHeight: 40 }}>
      <label
        style={{
          display: "flex",
          alignItems: "center",
          gap: 6,
          flex: "0 1 240px",
          minWidth: 120,
          height: 28,
          boxSizing: "border-box",
          padding: "0 8px",
          border: `1px solid ${searchFocused || searchValue.trim() ? purple[6] : slate[2]}`,
          borderRadius: radius.md,
          backgroundColor: searchFocused ? white : slate[0],
          boxShadow: searchFocused ? `0 0 0 1px var(--focus-bd), ${focusRing.glow}` : undefined,
          color: slate[5],
        }}
      >
        <Search size={13} aria-hidden="true" />
        <input
          ref={searchRef}
          data-shortcut="search"
          value={searchValue}
          onChange={(e) => onSearchChange(e.target.value)}
          onFocus={() => setSearchFocused(true)}
          onBlur={() => setSearchFocused(false)}
          onKeyDown={(e) => {
            // Escape clears a typed search and takes the key (KAN-605); on an empty search the
            // line's handler clears the selection next (KAN-1101).
            if (e.key !== "Escape" || e.nativeEvent.isComposing) return;
            if (searchValue !== "") {
              e.preventDefault();
              onSearchChange("");
            }
          }}
          placeholder={searchPlaceholder}
          aria-label={searchPlaceholder}
          autoComplete="off"
          style={{
            flex: "1 1 auto",
            minWidth: 0,
            height: 24,
            padding: 0,
            border: 0,
            background: "transparent",
            outline: "none",
            // The ring is the box's (above); the field's own would sit inside it.
            boxShadow: "none",
            fontSize: 13,
            color: slate[9],
          }}
        />
      </label>

      {filter && <FilterButton count={filter.count} panel={filter.panel} labels={L} />}

      <ViewMenu switches={switches} density={density} onDensityChange={onDensityChange} columns={columns} labels={L} />

      {exportSlot}
      <Tooltip label={L.refresh} events={TOOLTIP_EVENTS}>
        <IconButton onClick={onRefresh} aria-label={L.refresh}>
          <RefreshCw size={16} style={refreshing ? { opacity: 0.5 } : undefined} />
        </IconButton>
      </Tooltip>
      </div>
    </div>
  );
}

/** A view as a text tab: its name and, when known, its count. */
function ViewTab({ view, active, onSelect, labels: L }: { view: GridToolbarView; active: boolean; onSelect: () => void; labels: GridToolbarLabels }) {
  const count =
    view.count === undefined || view.count === null ? null : `${view.countIsEstimate ? "≥ " : ""}${formatNumber(view.count)}`;
  return (
    <button
      type="button"
      data-view-tab={view.id}
      aria-pressed={active}
      aria-label={count === null ? undefined : L.viewWithCount(view.label, count)}
      onClick={onSelect}
      style={{
        display: "inline-flex",
        alignItems: "center",
        height: 40,
        boxSizing: "border-box",
        padding: "2px 0 0",
        marginRight: 16,
        border: 0,
        borderBottom: `2px solid ${active ? purple[6] : "transparent"}`,
        background: "transparent",
        color: active ? purple[9] : slate[6],
        fontSize: 13,
        fontWeight: 600,
        whiteSpace: "nowrap",
        cursor: "pointer",
      }}
    >
      {view.label}
      {count !== null && (
        <span aria-hidden="true" style={{ marginLeft: 5, color: slate[4], fontSize: 12, fontWeight: 500, fontVariantNumeric: "tabular-nums" }}>
          {count}
        </span>
      )}
    </button>
  );
}

/** «Filter» with the count of filters set; its popover holds the caller's panel. */
function FilterButton({ count, panel, labels: L }: { count: number; panel: ReactNode; labels: GridToolbarLabels }) {
  const [opened, setOpened] = useState(false);
  const dropdownRef = useRef<HTMLDivElement>(null);
  const close = useCallback(() => setOpened(false), []);
  useEscapeClosesPanel(opened, close, dropdownRef);
  return (
    <Popover opened={opened} onChange={setOpened} position="bottom-end" shadow="md" width={280} trapFocus returnFocus withinPortal>
      <Popover.Target>
        <button
          type="button"
          aria-label={count > 0 ? L.filterWithCount(count) : undefined}
          onClick={() => setOpened((o) => !o)}
          style={toolbarButtonStyle(opened || count > 0)}
        >
          <ListFilter size={13} aria-hidden="true" />
          {L.filter}
          {count > 0 && (
            <span
              aria-hidden="true"
              style={{
                minWidth: 16,
                height: 16,
                boxSizing: "border-box",
                padding: "0 4px",
                borderRadius: radius.full,
                backgroundColor: purple[6],
                color: white,
                fontSize: 11,
                lineHeight: "16px",
                textAlign: "center",
              }}
            >
              {count}
            </span>
          )}
        </button>
      </Popover.Target>
      <Popover.Dropdown ref={dropdownRef} style={{ padding: spacing.sm }}>
        {panel}
      </Popover.Dropdown>
    </Popover>
  );
}

/** «Ansicht», in the drawing's order: the page's switches, the row height, the columns. */
function ViewMenu({
  switches,
  density,
  onDensityChange,
  columns,
  labels: L,
}: {
  switches?: GridToolbarSwitch[];
  density: Density;
  onDensityChange: (density: Density) => void;
  columns?: Omit<ColumnChooserProps, "labels" | "listMaxHeight">;
  labels: GridToolbarLabels;
}) {
  const [opened, setOpened] = useState(false);
  const dropdownRef = useRef<HTMLDivElement>(null);
  const close = useCallback(() => setOpened(false), []);
  useEscapeClosesPanel(opened, close, dropdownRef);
  const compact = density === "compact";
  return (
    <Popover opened={opened} onChange={setOpened} position="bottom-end" shadow="md" width={360} trapFocus returnFocus withinPortal>
      <Popover.Target>
        <button type="button" onClick={() => setOpened((o) => !o)} style={toolbarButtonStyle(opened)}>
          <SlidersHorizontal size={13} aria-hidden="true" />
          {L.view}
        </button>
      </Popover.Target>
      <Popover.Dropdown
        ref={dropdownRef}
        aria-label={L.view}
        // Never taller than the window: a long column list scrolls inside the menu.
        style={{ padding: 12, display: "flex", flexDirection: "column", gap: 12, maxHeight: "calc(100vh - 96px)", overflowY: "auto" }}
      >
        {switches && switches.length > 0 && (
          <div style={{ display: "flex", flexDirection: "column", gap: 2, paddingBottom: 10, borderBottom: `1px solid ${slate[1]}` }}>
            {switches.map((s) => (
              <button
                key={s.id}
                type="button"
                role="switch"
                aria-checked={s.checked}
                onClick={() => s.onChange(!s.checked)}
                style={{ display: "flex", alignItems: "center", gap: 12, width: "100%", padding: "5px 0", border: 0, background: "transparent", textAlign: "start", color: slate[9], cursor: "pointer" }}
              >
                <span style={{ flex: "1 1 auto", display: "flex", flexDirection: "column" }}>
                  <span style={{ fontSize: 13, fontWeight: 600 }}>{s.label}</span>
                  {s.hint && <span style={{ fontSize: 12, color: slate[5] }}>{s.hint}</span>}
                </span>
                <SwitchKnob on={s.checked} />
              </button>
            ))}
          </div>
        )}

        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          <span style={{ flex: "0 0 96px", fontSize: 13, fontWeight: 600, color: slate[9] }}>{L.rowHeight}</span>
          <span role="group" aria-label={L.rowHeight} style={{ display: "flex", gap: 6, flex: "1 1 auto" }}>
            <button type="button" aria-pressed={compact} onClick={() => onDensityChange("compact")} style={segmentStyle(compact)}>
              {L.compact}
            </button>
            <button type="button" aria-pressed={!compact} onClick={() => onDensityChange("default")} style={segmentStyle(!compact)}>
              {L.roomy}
            </button>
          </span>
        </div>

        {columns && (
          <div role="group" aria-label={L.columns} style={{ display: "flex", flexDirection: "column", gap: 4, margin: "0 -12px -12px", borderTop: `1px solid ${slate[1]}` }}>
            <span style={{ padding: "10px 12px 0", fontSize: 13, fontWeight: 600, color: slate[9] }}>{L.columns}</span>
            <ColumnChooser {...columns} labels={L.columnChooser} listMaxHeight={260} />
          </div>
        )}
      </Popover.Dropdown>
    </Popover>
  );
}

function SwitchKnob({ on }: { on: boolean }) {
  return (
    <span
      aria-hidden="true"
      style={{
        position: "relative",
        flex: "0 0 auto",
        width: 30,
        height: 18,
        borderRadius: radius.full,
        backgroundColor: on ? purple[6] : slate[3],
      }}
    >
      <span
        style={{
          position: "absolute",
          top: 2,
          left: on ? 14 : 2,
          width: 14,
          height: 14,
          borderRadius: radius.full,
          backgroundColor: white,
        }}
      />
    </span>
  );
}

function toolbarButtonStyle(on: boolean) {
  return {
    display: "inline-flex",
    alignItems: "center",
    gap: 6,
    height: 28,
    padding: "0 10px",
    border: `1px solid ${on ? purple[3] : "transparent"}`,
    borderRadius: radius.md,
    background: on ? purple[0] : "transparent",
    color: on ? purple[9] : slate[7],
    fontSize: typography.label.size,
    fontWeight: 600,
    whiteSpace: "nowrap",
    cursor: "pointer",
  } as const;
}

function segmentStyle(on: boolean) {
  return {
    flex: "1 1 0",
    height: 28,
    padding: "0 8px",
    border: `1px solid ${on ? purple[6] : slate[2]}`,
    borderRadius: radius.md,
    background: on ? purple[0] : white,
    color: on ? purple[9] : slate[7],
    fontSize: typography.label.size,
    fontWeight: 600,
    whiteSpace: "nowrap",
    cursor: "pointer",
  } as const;
}

/** As the action bar's (KAN-420): Mantine's Tooltip clones its child with a ref and handlers. */
const IconButton = forwardRef<HTMLButtonElement, ButtonHTMLAttributes<HTMLButtonElement> & { "aria-label": string }>(
  function IconButton({ children, style, ...rest }, ref) {
    return (
      <button
        ref={ref}
        type="button"
        {...rest}
        style={{
          width: 28,
          height: 28,
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          border: "none",
          background: "none",
          borderRadius: radius.md,
          color: slate[6],
          cursor: "pointer",
          ...style,
        }}
      >
        {children}
      </button>
    );
  },
);
