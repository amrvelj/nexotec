import { useEffect, useId, useRef, useState, type CSSProperties, type KeyboardEvent, type ReactNode } from "react";
import { ArrowDown, ArrowUp, ChevronLeft, X } from "lucide-react";
import { purple, radius, semantic, slate, spacing, white } from "../tokens";
import { ChfInput } from "../format/ChfInput";
import { formatNumber } from "../format/swissNumber";
import { VISUALLY_HIDDEN } from "../components/FieldHint";
import { NumberInput } from "../components/NumberInput";
import { DateInput, type DateInputLabels } from "../components/DateInput";
import { readTypedDay } from "../components/typedEntry";
import {
  conditionsForField,
  EMPTY_SET_VALUE,
  type FilterFieldDef,
  type FilterPredicate,
} from "./filterPredicate";
import type { SortDirection } from "./types";

/** One value a text column offers to tick (its known values); a select's come from its options. */
export interface FilterEditorValue {
  value: string;
  label: string;
}

export interface FilterEditorProps {
  field: FilterFieldDef;
  /** The field's one filter (ADR-102), or none. */
  predicate: FilterPredicate | undefined;
  /** The field's new filter, or `null` when it holds none any more. Called on every change: the
   * editor applies as the user ticks or types, as the drawing does. */
  onChange: (predicate: FilterPredicate | null) => void;
  /** The column's sort: omitted when the column does not sort or is not shown. */
  sort?: { direction: SortDirection | null; onSort: (direction: SortDirection) => void };
  /** «Spalte ausblenden»: omitted for a column that cannot be hidden or is not shown. */
  onHide?: () => void;
  onClose: () => void;
  /** «‹ Alle Felder»: back to the field list, when opened from «Filter». */
  onBack?: () => void;
  /** A text column's values to tick (a set field, ADR-377 (2)); a select's come from its options.
   * Without them a text column offers «enthält». */
  values?: FilterEditorValue[];
  /** The records holding each value, when the caller knows (the drawing shows them beside the
   * values to tick), by value; «(leer)»'s under `EMPTY_SET_VALUE`. */
  counts?: Record<string, number>;
  labels: FilterEditorLabels;
}

/** Every string the editor shows or announces, translated by the caller (KAN-364). */
export interface FilterEditorLabels {
  close: string;
  /** «‹ Alle Felder». */
  back: string;
  sort: string;
  /** By the column's kind: «A bis Z», «Kleinste», «Älteste»; a rank-sorted one «Aufsteigend». */
  sortAscending: Record<SortWords, string>;
  sortDescending: Record<SortWords, string>;
  values: string;
  atLeast: string;
  atMost: string;
  /** Between the two bounds — «bis». */
  rangeTo: string;
  /** Under a date's bounds — «Datum (TT.MM.JJJJ) oder nur das Jahr.» */
  dateHint: string;
  /** A date bound's own texts: its calendar and its refusal (KAN-1692). */
  dateInput: DateInputLabels;
  /** Said in place while the first bound is above the second. */
  invalidRange: string;
  /** The text input's placeholder — «enthält …». */
  contains: string;
  /** The text input's accessible name — «Marke enthält». */
  containsLabel: (field: string) => string;
  /** «Nur leere», when the field names no wording of its own. */
  onlyEmpty: string;
  /** A set's empty member — «(leer)». */
  emptyValue: string;
  yes: string;
  no: string;
  removeFilter: string;
  hideColumn: string;
}

type Kind = "set" | "range" | "date" | "text" | "yesNo";

function kindOf(field: FilterFieldDef, values: FilterEditorValue[] | undefined): Kind {
  if (field.type === "select" || (field.type === "text" && values)) return "set";
  if (field.type === "number") return "range";
  if (field.type === "date") return "date";
  if (field.type === "boolean") return "yesNo";
  return "text";
}

type SortWords = "text" | "number" | "date" | "rank";

const sortKind = (field: FilterFieldDef): SortWords =>
  field.sortsByRank ? "rank" : field.type === "number" ? "number" : field.type === "date" ? "date" : "text";

/** A bound as the user types it: a day as every date field reads one (`readTypedDay`), or a year
 * alone («2026», its first day for «mindestens», its last for «höchstens»); `""` when emptied,
 * `null` when it is neither. */
export function parseEditorDay(text: string, upper: boolean): string | null {
  const year = /^\s*([1-9]\d{3})\s*$/.exec(text)?.[1];
  if (year) return upper ? `${year}-12-31` : `${year}-01-01`;
  return readTypedDay(text);
}

function base(field: FilterFieldDef, predicate: FilterPredicate | undefined) {
  return { id: predicate?.id ?? crypto.randomUUID(), fieldId: field.id, type: field.type };
}

type Bound = number | string | undefined;

/** The conditions a field's two bounds take (ADR-102: only what the field offers): a list-query
 * grid's `atLeast` / `atMost` / `between`, a date filtered in the browser's `onOrAfter` / `onOrBefore`. */
function boundConditions(offered: readonly string[]) {
  return {
    low: offered.includes("atLeast") ? "atLeast" : offered.includes("onOrAfter") ? "onOrAfter" : null,
    high: offered.includes("atMost") ? "atMost" : offered.includes("onOrBefore") ? "onOrBefore" : null,
    between: offered.includes("between"),
  };
}

function boundsOf(predicate: FilterPredicate | undefined): [Bound, Bound] {
  if (!predicate) return [undefined, undefined];
  if (predicate.condition === "between") return [predicate.value as Bound, predicate.valueTo];
  if (predicate.condition === "atLeast" || predicate.condition === "onOrAfter") return [predicate.value as Bound, undefined];
  if (predicate.condition === "atMost" || predicate.condition === "onOrBefore") return [undefined, predicate.value as Bound];
  return [undefined, undefined];
}

/** What a predicate says, for telling a change from outside from the editor's own. */
function sameFilter(a: FilterPredicate | null | undefined, b: FilterPredicate | null | undefined): boolean {
  const key = (p: FilterPredicate | null | undefined) =>
    p ? JSON.stringify([p.condition, p.value ?? null, p.valueTo ?? null, p.values ?? null]) : "";
  return key(a) === key(b);
}

/**
 * The one filter editor (ADR-377 (2); KAN-1204): the same from a column heading's sign and from
 * «Filter». For its column it offers sort up and down, then by the field's kind the values to tick
 * (a set, with «(leer)» where a value can be missing), «mindestens» and «höchstens» (a number or a
 * date) with «Nur leere», «enthält» (a text) with «Nur leere», or Ja / Nein / «(leer)» (a yes/no);
 * at the foot «Filter entfernen» and «Spalte ausblenden». A field holds one filter (ADR-102): every
 * change replaces it. Escape closes the editor (the caller returns the focus to where it opened).
 */
export function FilterEditor({ field, predicate, onChange, sort, onHide, onClose, onBack, values, counts, labels }: FilterEditorProps) {
  const L = labels;
  const titleId = useId();
  const offered = conditionsForField(field);
  const canBeEmpty = offered.includes("isEmpty");
  const kind = kindOf(field, values);
  const isEmptyNow = predicate?.condition === "isEmpty";
  // The bounds are typed into drafts (a half-typed or inverted range applies nothing yet); a filter
  // changed from outside, or removed or turned into «Nur leere» here, starts them afresh.
  const [draftsKey, setDraftsKey] = useState(0);
  const lastEmitted = useRef<FilterPredicate | null | undefined>(predicate);
  useEffect(() => {
    if (sameFilter(predicate, lastEmitted.current)) return;
    lastEmitted.current = predicate;
    setDraftsKey((k) => k + 1);
  }, [predicate]);
  const emit = (next: FilterPredicate | null, restartDrafts = false) => {
    lastEmitted.current = next;
    if (restartDrafts) setDraftsKey((k) => k + 1);
    onChange(next);
  };

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key !== "Escape") return;
    e.stopPropagation();
    onClose();
  };
  const toggleEmpty = (on: boolean) => emit(on ? { ...base(field, predicate), condition: "isEmpty" } : null, true);
  const emptyTick = (wording?: string) =>
    canBeEmpty && <Tick checked={isEmptyNow} onChange={toggleEmpty} label={wording ?? field.emptyLabel ?? L.onlyEmpty} />;

  let body: ReactNode = null;
  if (kind === "set") {
    const options: FilterEditorValue[] = [
      ...(values ?? (field.options ?? []).map((o) => ({ value: o.value, label: o.label }))),
      ...(canBeEmpty ? [{ value: EMPTY_SET_VALUE, label: L.emptyValue }] : []),
    ];
    const ticked =
      predicate?.condition === "in"
        ? (predicate.values ?? [])
        : (predicate?.condition === "is" || predicate?.condition === "equals") && typeof predicate.value === "string"
          ? [predicate.value]
          : isEmptyNow
            ? [EMPTY_SET_VALUE]
            : [];
    const toggle = (value: string) => {
      const next = ticked.includes(value) ? ticked.filter((v) => v !== value) : [...ticked, value];
      if (next.length === 0) return emit(null);
      if (next.length === 1 && next[0] === EMPTY_SET_VALUE) return emit({ ...base(field, predicate), condition: "isEmpty" });
      if (offered.includes("in")) return emit({ ...base(field, predicate), condition: "in", values: next });
      // A field without sets holds one value, the last one ticked, under its own «is» («equals» for a text).
      const one = field.type === "text" ? "equals" : "is";
      if (offered.includes(one)) emit({ ...base(field, predicate), condition: one, value: next[next.length - 1] });
    };
    body = (
      <div role="group" aria-label={L.values} style={{ display: "flex", flexDirection: "column", maxHeight: 236, overflow: "auto" }}>
        {options.map((o) => (
          <Tick
            key={o.value || "(empty)"}
            checked={ticked.includes(o.value)}
            onChange={() => toggle(o.value)}
            label={o.label}
            count={counts?.[o.value]}
          />
        ))}
      </div>
    );
  } else if (kind === "range" || kind === "date") {
    body = (
      <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
        <BoundsEditor
          key={draftsKey}
          field={field}
          kind={kind}
          initial={boundsOf(predicate)}
          conditions={boundConditions(offered)}
          onApply={(low, high, lastEdited) => {
            const c = boundConditions(offered);
            const make = (condition: string, value: Bound, valueTo?: Bound) =>
              ({ ...base(field, predicate), condition, value, ...(valueTo === undefined ? {} : { valueTo }) }) as FilterPredicate;
            if (low !== undefined && high !== undefined) {
              if (c.between) return emit(make("between", low, high));
              // No range on this field: the bound typed last holds its one filter.
              const which = lastEdited === "low" ? c.low : c.high;
              if (which) emit(make(which, lastEdited === "low" ? low : high));
              return;
            }
            if (low !== undefined && c.low) return emit(make(c.low, low));
            if (high !== undefined && c.high) return emit(make(c.high, high));
            if (low === undefined && high === undefined && predicate && predicate.condition !== "isEmpty") emit(null);
          }}
          labels={L}
        />
        {emptyTick()}
      </div>
    );
  } else if (kind === "text") {
    const q = predicate?.condition === "contains" && typeof predicate.value === "string" ? predicate.value : "";
    body = (
      <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
        {offered.includes("contains") && <input
          type="text"
          value={q}
          aria-label={L.containsLabel(field.label)}
          placeholder={L.contains}
          autoComplete="off"
          onChange={(e) => {
            const value = e.target.value;
            emit(value.trim() ? { ...base(field, predicate), condition: "contains", value } : null);
          }}
          style={inputStyle(Boolean(q.trim()))}
        />}
        {emptyTick()}
      </div>
    );
  } else {
    const current = isEmptyNow ? "empty" : predicate?.condition === "is" ? (predicate.value === false ? "no" : "yes") : null;
    const choose = (choice: "yes" | "no" | "empty") => {
      if (current === choice) return emit(null);
      if (choice === "empty") return toggleEmpty(true);
      emit({ ...base(field, predicate), condition: "is", value: choice === "yes" });
    };
    body = (
      <div role="group" aria-label={L.values} style={{ display: "flex", flexDirection: "column" }}>
        {offered.includes("is") && <Tick checked={current === "yes"} onChange={() => choose("yes")} label={L.yes} />}
        {offered.includes("is") && <Tick checked={current === "no"} onChange={() => choose("no")} label={L.no} />}
        {canBeEmpty && <Tick checked={current === "empty"} onChange={() => choose("empty")} label={L.emptyValue} />}
      </div>
    );
  }

  return (
    <div role="group" aria-labelledby={titleId} onKeyDown={onKeyDown} style={{ display: "flex", flexDirection: "column", gap: 10, width: 264 }}>
      {onBack && (
        <button type="button" onClick={onBack} style={{ ...linkStyle, alignSelf: "flex-start", fontSize: 12 }}>
          <ChevronLeft size={13} aria-hidden style={{ verticalAlign: "-2px" }} />
          {L.back}
        </button>
      )}
      <div style={{ display: "flex", alignItems: "center", gap: spacing.xs }}>
        <strong id={titleId} style={{ fontSize: 13 }}>
          {field.label}
        </strong>
        <button type="button" onClick={onClose} aria-label={L.close} style={{ ...plainButton, marginLeft: "auto", color: slate[5] }}>
          <X size={14} aria-hidden />
        </button>
      </div>
      {sort && (
        <div role="group" aria-label={L.sort} style={{ display: "flex", gap: 6 }}>
          {(["asc", "desc"] as const).map((d) => (
            <button
              key={d}
              type="button"
              aria-pressed={sort.direction === d}
              onClick={() => sort.onSort(d)}
              style={segmentStyle(sort.direction === d)}
            >
              {d === "asc" ? <ArrowUp size={12} aria-hidden /> : <ArrowDown size={12} aria-hidden />}
              {d === "asc" ? L.sortAscending[sortKind(field)] : L.sortDescending[sortKind(field)]}
            </button>
          ))}
        </div>
      )}
      {body}
      {(predicate || onHide) && (
        <div style={{ display: "flex", gap: 12, borderTop: `1px solid ${slate[1]}`, paddingTop: 8 }}>
          {predicate && (
            <button type="button" onClick={() => emit(null, true)} style={linkStyle}>
              {L.removeFilter}
            </button>
          )}
          {onHide && (
            <button type="button" onClick={onHide} style={{ ...linkStyle, marginLeft: "auto", color: slate[6] }}>
              {L.hideColumn}
            </button>
          )}
        </div>
      )}
    </div>
  );
}

function Tick({ checked, onChange, label, count }: { checked: boolean; onChange: (checked: boolean) => void; label: string; count?: number }) {
  return (
    <label style={{ display: "flex", gap: 8, alignItems: "center", fontSize: 13, padding: 4, borderRadius: radius.sm, cursor: "pointer" }}>
      <input
        type="checkbox"
        aria-label={label}
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
        style={{ width: 15, height: 15, margin: 0, accentColor: purple[6] }}
      />
      <span style={{ flex: "1 1 auto", minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{label}</span>
      {count !== undefined && (
        <span style={{ color: slate[4], fontSize: 12, fontVariantNumeric: "tabular-nums" }}>{formatNumber(count)}</span>
      )}
    </label>
  );
}

/** The two bounds as drafts: each applies once it is a number or a day (dd.MM.yyyy or a year,
 * KAN-1204; picked in the calendar, KAN-1692), a half-typed day applies nothing, and a first bound
 * above the second is said in place and applies nothing, the last valid filter staying (ADR-377 (3)).
 * Remounted (`key`) when the filter changes from outside. */
function BoundsEditor({
  field,
  kind,
  initial,
  conditions,
  onApply,
  labels,
}: {
  field: FilterFieldDef;
  kind: "range" | "date";
  initial: [Bound, Bound];
  conditions: ReturnType<typeof boundConditions>;
  onApply: (low: Bound, high: Bound, lastEdited: "low" | "high") => void;
  labels: FilterEditorLabels;
}) {
  const [bounds, setBounds] = useState<[Bound, Bound]>(initial);
  // Without a range (no `between`) a field holds one bound: typing one empties the other (ADR-102).
  const [cleared, setCleared] = useState({ low: 0, high: 0 });
  const [low, high] = bounds;
  const inverted = low !== undefined && high !== undefined && low > high;
  const set = (which: "low" | "high", v: Bound) => {
    const other = which === "low" ? "high" : "low";
    const oneOnly = !conditions.between && v !== undefined && bounds[other === "low" ? 0 : 1] !== undefined;
    const next: [Bound, Bound] = which === "low" ? [v, oneOnly ? undefined : high] : [oneOnly ? undefined : low, v];
    if (oneOnly) setCleared((c) => ({ ...c, [other]: c[other] + 1 }));
    setBounds(next);
    if (next[0] !== undefined && next[1] !== undefined && next[0] > next[1]) return;
    onApply(next[0], next[1], which);
  };
  const showLow = Boolean(conditions.low || conditions.between);
  const showHigh = Boolean(conditions.high || conditions.between);
  const input = (which: "low" | "high", label: string) =>
    kind === "date" ? (
      <DayBound key={`${which}-${cleared[which]}`} label={label} value={which === "low" ? low : high} upper={which === "high"} onChange={(v) => set(which, v)} labels={labels.dateInput} />
    ) : (
      <NumberBound key={`${which}-${cleared[which]}`} field={field} label={label} initial={which === "low" ? low : high} onChange={(v) => set(which, v)} />
    );
  return (
    <>
      {/* A grid, not a flex row: a date bound's refusal takes a line of its own below both. */}
      <div style={{ display: "grid", gridTemplateColumns: showLow && showHigh ? "minmax(0, 1fr) auto minmax(0, 1fr)" : "minmax(0, 1fr)", gap: 6, alignItems: "start" }}>
        {showLow && input("low", labels.atLeast)}
        {showLow && showHigh && (
          <span aria-hidden style={{ color: slate[4], lineHeight: "30px" }}>
            {labels.rangeTo}
          </span>
        )}
        {showHigh && input("high", labels.atMost)}
      </div>
      {kind === "date" && <span style={{ fontSize: 11.5, color: slate[5] }}>{labels.dateHint}</span>}
      {inverted && (
        <span role="alert" style={{ fontSize: 12, color: semantic.destructive.text }}>
          {labels.invalidRange}
        </span>
      )}
    </>
  );
}

/** A number bound; a CHF amount through `ChfInput` (ui-grid-filters). The typed text is the editor's
 * own, as a day bound's: a half-typed amount («0.», «12.») stays in the box and applies no bound until
 * it reads as a number (KAN-454). */
function NumberBound({ field, label, initial, onChange }: { field: FilterFieldDef; label: string; initial: Bound; onChange: (v: Bound) => void }) {
  const [typed, setTyped] = useState<string | number>(typeof initial === "number" && Number.isFinite(initial) ? initial : "");
  const emit = (v: string | number) => {
    setTyped(v);
    onChange(typeof v === "number" && Number.isFinite(v) ? v : undefined);
  };
  const on = typeof typed === "number" && Number.isFinite(typed);
  const common = {
    "aria-label": label, placeholder: label, value: typed, onChange: emit, hideControls: true, size: "xs" as const,
    styles: { input: on ? { borderColor: purple[6] } : {} },
  };
  return field.numberFormat === "chf" ? <ChfInput {...common} /> : <NumberInput {...common} thousandSeparator="'" decimalSeparator="." />;
}

/** A day bound: the kit's date field with its calendar (KAN-1692, ADR-475), reading a year alone too. It
 * applies the day as soon as the text reads as one; a text that reads as none keeps the bound applied
 * last, and is refused in words once the field is left. The calendar opens in place: the editor sits
 * in a popover, which a press in a portal would close. */
function DayBound({ label, value, upper, onChange, labels }: { label: string; value: Bound; upper: boolean; onChange: (v: Bound) => void; labels: DateInputLabels }) {
  const apply = (day: string) => onChange(day || undefined);
  return (
    <DateInput
      label={label}
      labels={{ ...labels, placeholder: label }}
      value={typeof value === "string" ? value : ""}
      read={(text) => parseEditorDay(text, upper)}
      onChange={apply}
      onReadable={apply}
      calendarInPlace
      size="xs"
      rightSectionWidth={26}
      styles={{
        root: { display: "contents" },
        // The placeholder shows it; the label itself is the field's name and tells its calendar's button apart.
        label: VISUALLY_HIDDEN,
        input: { paddingInlineStart: 8, ...(value === undefined ? {} : { borderColor: purple[6] }) },
        error: { gridColumn: "1 / -1", order: 1 },
      }}
    />
  );
}

const plainButton: CSSProperties = { border: 0, background: "transparent", padding: 0, cursor: "pointer", display: "flex" };
const linkStyle: CSSProperties = { ...plainButton, color: purple[7], fontWeight: 600, fontSize: 12.5 };

function segmentStyle(on: boolean): CSSProperties {
  return {
    flex: "1 1 0",
    display: "inline-flex",
    alignItems: "center",
    justifyContent: "center",
    gap: 4,
    height: 28,
    padding: "0 8px",
    borderRadius: radius.sm,
    fontSize: 12.5,
    fontWeight: 600,
    whiteSpace: "nowrap",
    cursor: "pointer",
    border: `1px solid ${on ? purple[6] : slate[2]}`,
    background: on ? purple[0] : white,
    color: on ? purple[9] : slate[7],
  };
}

function inputStyle(on: boolean): CSSProperties {
  return {
    boxSizing: "border-box",
    width: "100%",
    minWidth: 0,
    height: 30,
    border: `1px solid ${on ? purple[6] : slate[3]}`,
    borderRadius: radius.sm,
    padding: "0 8px",
    fontSize: 13,
    background: white,
  };
}
