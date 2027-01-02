import { Fragment, forwardRef, useCallback, useEffect, useRef, useState, type ButtonHTMLAttributes, type KeyboardEvent, type ReactNode, type Ref } from "react";
import { Popover, Tooltip } from "@mantine/core";
import { ListFilter, MoreHorizontal, Plus, RefreshCw, Search, SlidersHorizontal, Star, X } from "lucide-react";
import { focusRing, purple, radius, semantic, slate, spacing, typography, white } from "../tokens";
import { formatNumber } from "../format/swissNumber";
import { escapeBelongsToAPopupInside, useEscapeClosesPanel } from "../shell/escapeOwnership";
import { ColumnChooser, type ColumnChooserProps } from "./ColumnChooser";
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
  /** One of the user's own views (KAN-1284): after the standard ones, with a «⋯» when the line has `ownViews`. */
  own?: boolean;
  /** The user's default view: a ★ before its name. */
  isDefault?: boolean;
}

/** What the line does with a user's own views (KAN-1284). Omitted: no «Ansicht speichern», no «⋯». */
export interface GridToolbarOwnViews {
  /** Saves the current view (filters, sort, columns) under the name typed, trimmed and never empty. */
  onSave: (name: string) => void;
  /** Makes the view the user's default; `null` takes the default away. */
  onSetDefault: (id: string | null) => void;
  /** Called only after the user confirmed the question. */
  onDelete: (id: string) => void;
}

/** The texts of a user's own views on the line (KAN-1284). */
export interface GridToolbarOwnViewLabels {
  /** The text button at the end of the tabs — «Ansicht speichern» (drawn with a «+»). */
  saveView: string;
  /** The name field's placeholder and accessible name — «Name der Ansicht». */
  namePlaceholder: string;
  save: string;
  /** The «⋯» of an own tab, read out — «Aktionen für «Meine Occasionen»». */
  actions: (name: string) => string;
  /** The default own tab, read out: its name and that it is the default — «Meine Occasionen, Standardansicht» (the ★ itself is silent). */
  defaultName: (name: string) => string;
  setDefault: string;
  unsetDefault: string;
  delete: string;
  deleteQuestion: (name: string) => string;
  cancel: string;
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
  /** Saving, starring and deleting a user's own views (KAN-1284). */
  ownViews?: GridToolbarOwnViews;

  /** The search box (KAN-1207): omitted, the line has none — a grid whose endpoint does not search
   * shows no box that would search nothing. */
  search?: GridToolbarSearch;

  /** «Filter» with the count of filters set. Its popover holds `panel` (`GridFilterPanel`: the
   * fields, each opening the one filter editor), given the popover's close and the field a chip
   * opened it on. `chips`: the chips line under the toolbar, one per filter set, drawn only while
   * one is (ADR-377 (2)). Omitted: no filters. */
  filter?: {
    count: number;
    panel: ReactNode | ((close: () => void, fieldId: string | null) => ReactNode);
    chips?: GridFilterChip[];
    onClearAll?: () => void;
  };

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

/** One chip of the chips line: a filter set, its text in the user's words (`describePredicate`). */
export interface GridFilterChip {
  fieldId: string;
  /** «Status: Verfügbar, Reserviert». */
  label: string;
  /** The field's name, for the chip's ✕ — «Filter entfernen: Status». */
  field: string;
  onRemove: () => void;
  /** `false`: a filter that only a link sets and that has no editor (KAN-1668: one contact's orders).
   * Its text is then no button, its ✕ removes it. */
  editable?: boolean;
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
  ownViews: GridToolbarOwnViewLabels;
  /** A chip's ✕ — «Filter entfernen: Status». */
  removeFilter: (field: string) => string;
  /** The chips line's end — «Alle entfernen». */
  clearAllFilters: string;
}

// KAN-420: an icon-only button names itself on keyboard focus too.
const TOOLTIP_EVENTS = { hover: true, focus: true, touch: false };

/** The line's search: the value, its change, the screen's own hint («Suchen: Nummer, Modell, VIN …»). */
export interface GridToolbarSearch {
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
}

/**
 * The toolbar line of a list (ADR-377 (1); UI/UX Specification, «The Action Bar», amended
 * 15.12.2026; KAN-1204, UIR-01 PR 2), drawn first on the grid's own card (`DataGrid`'s
 * `toolbar`): the views as text tabs with their counts, the search field, «Filter» with the
 * count of filters set, the menu «Ansicht», then export and refresh at the right end. It
 * replaced the old action bar, its view control and its density and columns icons; every list
 * and record-tab grid is on it (UIR-02 to UIR-04, KAN-1205 to KAN-1207).
 *
 * Row height offers compact and roomy: rows are one line at both (ADR-377 (6)), so roomy is the
 * `default` height and a stored `comfortable` reads as roomy. A user's own views are tabs after
 * the standard ones (★ on the default); «+ Ansicht speichern» ends the tabs and each own tab has a
 * «⋯» with «Als Standard» and «Löschen» (Anto, KAN-1284, option 1). «Spalten» is the whole column
 * chooser (ADR-396 (3)).
 */
export function GridToolbar({
  views,
  activeViewId,
  onSelectView,
  ownViews,
  search,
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
  const tabsRef = useRef<HTMLDivElement>(null);
  // «Filter»'s popover, opened by its button or on a chip's field (the chip edits its filter).
  const [filterOpen, setFilterOpen] = useState(false);
  const [filterField, setFilterField] = useState<string | null>(null);
  // Each opening draws the panel afresh: a chip clicked while «Filter» is open (or still closing)
  // shows its own field's editor, never the panel's previous one (review of 2877e4b).
  const [filterOpening, setFilterOpening] = useState(0);
  const openFilter = useCallback((fieldId: string | null) => {
    setFilterField(fieldId);
    setFilterOpening((n) => n + 1);
    setFilterOpen(true);
  }, []);
  const onFilterOpenedChange = useCallback((o: boolean) => (o ? openFilter(null) : setFilterOpen(false)), [openFilter]);
  const filterButtonRef = useRef<HTMLButtonElement>(null);
  const chipsRef = useRef<HTMLDivElement>(null);
  // After a chip is removed, the focus goes to the chip now in its place, or to «Filter» when none is left.
  const focusAfterRemoval = useCallback((index: number) => {
    requestAnimationFrame(() => {
      const left = chipsRef.current?.querySelectorAll<HTMLElement>("[data-chip]") ?? [];
      (left.length > 0 ? left[Math.min(index, left.length - 1)].querySelector("button") : filterButtonRef.current)?.focus();
    });
  }, []);
  // After a deleted view's tab is gone (the next frame), the first tab takes the focus (KAN-1284).
  const focusFirstTab = useCallback(() => {
    requestAnimationFrame(() => tabsRef.current?.querySelector<HTMLButtonElement>("[data-view-tab]")?.focus());
  }, []);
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

  const chips = filter?.chips ?? [];
  return (
    <>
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
      <div ref={tabsRef} role="group" aria-label={L.views} style={{ display: "flex", flexWrap: "wrap", flex: "1 1 auto", minWidth: 0 }}>
        {views.map((view) => (
          <span key={view.id} style={{ display: "inline-flex", alignItems: "center", marginRight: 16 }}>
            <ViewTab view={view} active={view.id === activeViewId} onSelect={() => onSelectView(view.id)} labels={L} />
            {ownViews && view.own && <OwnViewMenu view={view} ownViews={ownViews} labels={L.ownViews} afterDelete={focusFirstTab} />}
          </span>
        ))}
        {ownViews && <SaveViewButton onSave={ownViews.onSave} labels={L.ownViews} />}
      </div>

      {/* The search and the controls after it are one cluster at the right end: on a narrow
          window it wraps under the tabs as a whole, never splitting the search from «Filter». */}
      <div style={{ display: "flex", alignItems: "center", gap: 6, flex: "0 1 auto", marginLeft: "auto", minWidth: 0, minHeight: 40 }}>
      {search && (
        <label
          style={{
            display: "flex",
            alignItems: "center",
            gap: 6,
            // The width as well as the basis (KAN-1833): the cluster takes its size from its content, and a
            // basis alone does not count there, so the box was as wide as the browser's own text field.
            width: 240,
            flex: "0 1 240px",
            minWidth: 120,
            height: 28,
            boxSizing: "border-box",
            padding: "0 8px",
            border: `1px solid ${searchFocused || search.value.trim() ? purple[6] : slate[2]}`,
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
            value={search.value}
            onChange={(e) => search.onChange(e.target.value)}
            onFocus={() => setSearchFocused(true)}
            onBlur={() => setSearchFocused(false)}
            onKeyDown={(e) => {
              // Escape clears a typed search and takes the key (KAN-605); on an empty search the
              // line's handler clears the selection next (KAN-1101).
              if (e.key !== "Escape" || e.nativeEvent.isComposing) return;
              if (search.value !== "") {
                e.preventDefault();
                search.onChange("");
              }
            }}
            placeholder={search.placeholder}
            aria-label={search.placeholder}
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
      )}

      {filter && (
        <FilterButton
          buttonRef={filterButtonRef}
          count={filter.count}
          panel={filter.panel}
          opened={filterOpen}
          onOpenedChange={onFilterOpenedChange}
          fieldId={filterField}
          opening={filterOpening}
          labels={L}
        />
      )}

      <ViewMenu switches={switches} density={density} onDensityChange={onDensityChange} columns={columns} labels={L} />

      {exportSlot}
      <Tooltip label={L.refresh} events={TOOLTIP_EVENTS}>
        <IconButton onClick={onRefresh} aria-label={L.refresh}>
          <RefreshCw size={16} style={refreshing ? { opacity: 0.5 } : undefined} />
        </IconButton>
      </Tooltip>
      </div>
    </div>
    {chips.length > 0 && (
      <ChipsLine
        ref={chipsRef}
        chips={chips}
        onEdit={openFilter}
        onRemoved={focusAfterRemoval}
        onClearAll={
          filter?.onClearAll &&
          (() => {
            filter.onClearAll?.();
            focusAfterRemoval(0);
          })
        }
        labels={L}
      />
    )}
    </>
  );
}

/**
 * The chips line under the toolbar (ADR-377 (2); the drawing's `gChips`), drawn only while a filter is
 * set: one chip per filter, its text a click that opens the filter's editor in «Filter», its ✕
 * removing it («Filter entfernen: Status»), then «Alle entfernen».
 */
const ChipsLine = forwardRef<
  HTMLDivElement,
  { chips: GridFilterChip[]; onEdit: (fieldId: string) => void; onRemoved: (index: number) => void; onClearAll?: () => void; labels: GridToolbarLabels }
>(function ChipsLine({ chips, onEdit, onRemoved, onClearAll, labels: L }, ref) {
  return (
    <div
      ref={ref}
      data-grid-filter-chips=""
      style={{
        display: "flex",
        flexWrap: "wrap",
        alignItems: "center",
        gap: 6,
        padding: "6px 12px",
        borderBottom: `1px solid ${slate[2]}`,
        backgroundColor: white,
      }}
    >
      {chips.map((chip, index) => (
        <span
          key={chip.fieldId}
          data-chip=""
          style={{
            display: "inline-flex",
            alignItems: "center",
            height: 24,
            border: `1px solid ${purple[2]}`,
            borderRadius: radius.sm,
            backgroundColor: purple[0],
            overflow: "hidden",
          }}
        >
          {chip.editable === false ? (
            <span style={chipText}>{chip.label}</span>
          ) : (
            <button type="button" data-chip-edit="" onClick={() => onEdit(chip.fieldId)} style={{ ...chipButton, ...chipText }}>
              {chip.label}
            </button>
          )}
          <button
            type="button"
            aria-label={L.removeFilter(chip.field)}
            onClick={() => {
              chip.onRemove();
              onRemoved(index);
            }}
            style={{ ...chipButton, color: purple[7], padding: "0 7px 0 3px" }}
          >
            <X size={11} aria-hidden="true" />
          </button>
        </span>
      ))}
      {onClearAll && (
        <button type="button" onClick={onClearAll} style={{ ...chipButton, height: 24, color: purple[7], fontWeight: 600, fontSize: 12.5, padding: "0 4px" }}>
          {L.clearAllFilters}
        </button>
      )}
    </div>
  );
});

const chipText = { color: purple[9], fontSize: 12, fontWeight: 500, padding: "0 4px 0 8px" } as const;
const chipButton = { display: "inline-flex", alignItems: "center", height: 24, border: 0, background: "transparent", cursor: "pointer" } as const;

/** A view as a text tab: its name and, when known, its count. */
function ViewTab({ view, active, onSelect, labels: L }: { view: GridToolbarView; active: boolean; onSelect: () => void; labels: GridToolbarLabels }) {
  const count =
    view.count === undefined || view.count === null ? null : `${view.countIsEstimate ? "≥ " : ""}${formatNumber(view.count)}`;
  const name = view.own && view.isDefault ? L.ownViews.defaultName(view.label) : null;
  return (
    <button
      type="button"
      data-view-tab={view.id}
      aria-pressed={active}
      aria-label={count === null ? (name ?? undefined) : L.viewWithCount(name ?? view.label, count)}
      onClick={onSelect}
      style={{
        display: "inline-flex",
        alignItems: "center",
        height: 40,
        boxSizing: "border-box",
        padding: "2px 0 0",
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
      {view.own && view.isDefault && (
        <Star
          size={12}
          aria-hidden="true"
          fill={semantic.warning.text}
          color={semantic.warning.text}
          style={{ marginRight: 4, flexShrink: 0 }}
        />
      )}
      {view.label}
      {count !== null && (
        <span aria-hidden="true" style={{ marginLeft: 5, color: slate[4], fontSize: 12, fontWeight: 500, fontVariantNumeric: "tabular-nums" }}>
          {count}
        </span>
      )}
    </button>
  );
}

/** «+ Ansicht speichern» at the end of the tabs (KAN-1284): a quiet text button that asks for a name. */
function SaveViewButton({ onSave, labels: L }: { onSave: (name: string) => void; labels: GridToolbarOwnViewLabels }) {
  const [opened, setOpened] = useState(false);
  const [name, setName] = useState("");
  const dropdownRef = useRef<HTMLDivElement>(null);
  const close = useCallback(() => {
    setOpened(false);
    setName("");
  }, []);
  useEscapeClosesPanel(opened, close, dropdownRef);
  const commit = () => {
    const trimmed = name.trim();
    if (!trimmed) return;
    onSave(trimmed);
    close();
  };
  return (
    <Popover opened={opened} onChange={(o) => (o ? setOpened(true) : close())} position="bottom-start" shadow="md" width={260} trapFocus returnFocus withinPortal>
      <Popover.Target>
        <button
          type="button"
          onClick={() => (opened ? close() : setOpened(true))}
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 3,
            height: 40,
            padding: 0,
            border: 0,
            background: "transparent",
            color: purple[6],
            fontSize: 13,
            fontWeight: 600,
            whiteSpace: "nowrap",
            cursor: "pointer",
          }}
        >
          <Plus size={13} aria-hidden="true" />
          {L.saveView}
        </button>
      </Popover.Target>
      <Popover.Dropdown ref={dropdownRef} style={{ padding: spacing.sm }}>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            commit();
          }}
          style={{ display: "flex", gap: spacing.xs }}
        >
          <input
            autoFocus
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder={L.namePlaceholder}
            aria-label={L.namePlaceholder}
            style={{ flex: 1, minWidth: 0, height: 28, boxSizing: "border-box", border: `1px solid ${slate[3]}`, borderRadius: radius.sm, padding: "0 8px", fontSize: 13 }}
          />
          <button type="submit" style={{ ...toolbarButtonStyle(true), height: 28 }}>
            {L.save}
          </button>
        </form>
      </Popover.Dropdown>
    </Popover>
  );
}

/** The «⋯» right after an own tab (KAN-1284): «Als Standard» and «Löschen», which asks first. */
function OwnViewMenu({
  view,
  ownViews,
  labels: L,
  afterDelete,
}: {
  view: GridToolbarView;
  ownViews: GridToolbarOwnViews;
  labels: GridToolbarOwnViewLabels;
  /** The tab and this «⋯» go away with the view: focus goes back to the tabs, not to the page. */
  afterDelete: () => void;
}) {
  const [opened, setOpened] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const dropdownRef = useRef<HTMLDivElement>(null);
  const close = useCallback(() => {
    setOpened(false);
    setConfirming(false);
  }, []);
  useEscapeClosesPanel(opened, close, dropdownRef);
  const item = (danger: boolean) => ({
    display: "flex",
    alignItems: "center",
    gap: 6,
    width: "100%",
    padding: "6px 8px",
    border: 0,
    borderRadius: radius.sm,
    background: "transparent",
    color: danger ? semantic.destructive.text : slate[8],
    fontSize: 13,
    textAlign: "start" as const,
    cursor: "pointer",
  });
  return (
    <Popover opened={opened} onChange={(o) => (o ? setOpened(true) : close())} position="bottom-start" shadow="md" width={200} trapFocus returnFocus withinPortal>
      <Popover.Target>
        <button
          type="button"
          aria-label={L.actions(view.label)}
          aria-expanded={opened}
          onClick={() => (opened ? close() : setOpened(true))}
          style={{
            display: "inline-flex",
            alignItems: "center",
            justifyContent: "center",
            width: 20,
            height: 18,
            marginLeft: 4,
            padding: 0,
            border: 0,
            borderRadius: radius.sm,
            background: opened ? purple[1] : slate[1],
            color: opened ? purple[7] : slate[5],
            cursor: "pointer",
          }}
        >
          <MoreHorizontal size={13} aria-hidden="true" />
        </button>
      </Popover.Target>
      <Popover.Dropdown ref={dropdownRef} style={{ padding: 4 }}>
        {confirming ? (
          <div style={{ padding: 4 }}>
            <div style={{ fontSize: 13, color: slate[8], marginBottom: spacing.sm }}>{L.deleteQuestion(view.label)}</div>
            <div style={{ display: "flex", justifyContent: "flex-end", gap: spacing.xs }}>
              {/* The safe answer takes the focus: Enter twice on «Löschen» never deletes. */}
              <button type="button" autoFocus onClick={close} style={{ ...toolbarButtonStyle(false), height: 28 }}>
                {L.cancel}
              </button>
              <button
                type="button"
                onClick={() => {
                  close();
                  ownViews.onDelete(view.id);
                  afterDelete();
                }}
                style={{ ...toolbarButtonStyle(false), height: 28, color: semantic.destructive.text, borderColor: semantic.destructive.border }}
              >
                {L.delete}
              </button>
            </div>
          </div>
        ) : (
          <>
            <button
              type="button"
              onClick={() => {
                close();
                ownViews.onSetDefault(view.isDefault ? null : view.id);
              }}
              style={item(false)}
            >
              <Star size={13} aria-hidden="true" fill={view.isDefault ? "none" : semantic.warning.text} color={semantic.warning.text} />
              {view.isDefault ? L.unsetDefault : L.setDefault}
            </button>
            <button type="button" onClick={() => setConfirming(true)} style={item(true)}>
              {L.delete}
            </button>
          </>
        )}
      </Popover.Dropdown>
    </Popover>
  );
}

/** «Filter» with the count of filters set; its popover holds the caller's panel. */
function FilterButton({
  buttonRef,
  count,
  panel,
  opened,
  onOpenedChange,
  fieldId,
  opening,
  labels: L,
}: {
  buttonRef: Ref<HTMLButtonElement>;
  count: number;
  panel: NonNullable<GridToolbarProps["filter"]>["panel"];
  opened: boolean;
  onOpenedChange: (opened: boolean) => void;
  /** The field a chip opened the popover on, its editor shown at once; `null`: the field list. */
  fieldId: string | null;
  /** Counts the openings: the panel is drawn afresh for each. */
  opening: number;
  labels: GridToolbarLabels;
}) {
  const dropdownRef = useRef<HTMLDivElement>(null);
  const setOpened = (next: boolean | ((o: boolean) => boolean)) => onOpenedChange(typeof next === "function" ? next(opened) : next);
  const close = useCallback(() => onOpenedChange(false), [onOpenedChange]);
  // `useEscapeClosesPanel` closes the panel and leaves an Escape in a popup inside it (a day bound's
  // calendar, KAN-1692) to that popup; Mantine's own `closeOnEscape` would take both.
  useEscapeClosesPanel(opened, close, dropdownRef);
  return (
    <Popover opened={opened} onChange={setOpened} position="bottom-end" shadow="md" width={280} trapFocus returnFocus withinPortal closeOnEscape={false}>
      <Popover.Target>
        <button
          ref={buttonRef}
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
        <Fragment key={opening}>{typeof panel === "function" ? panel(close, fieldId) : panel}</Fragment>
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
