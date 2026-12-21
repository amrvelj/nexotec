import { useEffect, useId, useState, type CSSProperties, type KeyboardEvent, type ReactNode } from "react";
import { NumberInput } from "@mantine/core";
import { X } from "lucide-react";
import { purple, radius, semantic, slate, spacing, white } from "../tokens";
import { ChfInput } from "../format/ChfInput";
import { formatNumber } from "../format/swissNumber";
import {
  conditionsForField,
  EMPTY_SET_VALUE,
  isValidIsoDay,
  type FilterFieldDef,
  type FilterPredicate,
} from "./filterPredicate";
import type { SortDirection } from "./types";

/** One value a set column offers to tick: a select's option, or a text column's known value. */
export interface FilterEditorValue {
  value: string;
  label: string;
  /** The records holding it, when the caller knows (the drawing shows it beside the value). */
  count?: number;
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
  /** Counts beside a select's options, by value («(leer)» under `EMPTY_SET_VALUE`). */
  counts?: Record<string, number>;
  labels: FilterEditorLabels;
}

/** Every string the editor shows or announces, translated by the caller (KAN-364). */
export interface FilterEditorLabels {
  close: string;
  /** «‹ Alle Felder». */
  back: string;
  sort: string;
  sortAscending: Record<"text" | "number" | "date", string>;
  sortDescending: Record<"text" | "number" | "date", string>;
  values: string;
  atLeast: string;
  atMost: string;
  /** Between the two bounds — «bis». */
  rangeTo: string;
  /** Under a date's bounds — «Datum (TT.MM.JJJJ) oder nur das Jahr.» */
  dateHint: string;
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

const sortKind = (field: FilterFieldDef) => (field.type === "number" ? "number" : field.type === "date" ? "date" : "text");

/** A day as the user types it — «12.03.2026», or a year alone («2026», the first or last day
 * of it) — as an ISO day; `null` when it is no day. */
export function parseEditorDay(text: string, upper: boolean): string | null {
  const t = text.trim();
  const year = /^(\d{4})$/.exec(t);
  if (year) return upper ? `${year[1]}-12-31` : `${year[1]}-01-01`;
  const m = /^(\d{1,2})\.(\d{1,2})\.(\d{4})$/.exec(t);
  if (!m) return null;
  const iso = `${m[3]}-${m[2].padStart(2, "0")}-${m[1].padStart(2, "0")}`;
  return isValidIsoDay(iso) ? iso : null;
}

/** An ISO day as the editor shows it: dd.MM.yyyy. */
function showDay(iso: unknown): string {
  if (!isValidIsoDay(iso)) return "";
  const [y, m, d] = iso.split("-");
  return `${d}.${m}.${y}`;
}

function base(field: FilterFieldDef, predicate: FilterPredicate | undefined) {
  return { id: predicate?.id ?? crypto.randomUUID(), fieldId: field.id, type: field.type };
}

/** The two bounds as one predicate (ADR-377 (3)): both → `between`, one → «mindestens» or
 * «höchstens», none → no filter. A first bound above the second keeps nothing back: `null`. */
function boundsPredicate(
  field: FilterFieldDef,
  predicate: FilterPredicate | undefined,
  low: number | string | undefined,
  high: number | string | undefined
): FilterPredicate | null {
  const has = (v: unknown) => v !== undefined && v !== "";
  if (has(low) && has(high)) {
    if (low! > high!) return null;
    return { ...base(field, predicate), condition: "between", value: low, valueTo: high };
  }
  if (has(low)) return { ...base(field, predicate), condition: "atLeast", value: low };
  if (has(high)) return { ...base(field, predicate), condition: "atMost", value: high };
  return null;
}

function boundsOf(predicate: FilterPredicate | undefined): [unknown, unknown] {
  if (!predicate) return [undefined, undefined];
  if (predicate.condition === "between") return [predicate.value, predicate.valueTo];
  if (predicate.condition === "atLeast") return [predicate.value, undefined];
  if (predicate.condition === "atMost") return [undefined, predicate.value];
  return [undefined, undefined];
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

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key !== "Escape") return;
    e.stopPropagation();
    onClose();
  };
  const toggleEmpty = (on: boolean) => onChange(on ? { ...base(field, predicate), condition: "isEmpty" } : null);
  const emptyTick = (wording?: string) =>
    canBeEmpty && <Tick checked={isEmptyNow} onChange={toggleEmpty} label={wording ?? field.emptyLabel ?? L.onlyEmpty} />;

  let body: ReactNode = null;
  if (kind === "set") {
    const options: FilterEditorValue[] = [
      ...(values ?? (field.options ?? []).map((o) => ({ value: o.value, label: o.label, count: counts?.[o.value] }))),
      ...(canBeEmpty ? [{ value: EMPTY_SET_VALUE, label: L.emptyValue, count: counts?.[EMPTY_SET_VALUE] }] : []),
    ];
    const ticked =
      predicate?.condition === "in"
        ? (predicate.values ?? [])
        : predicate?.condition === "is" && typeof predicate.value === "string"
          ? [predicate.value]
          : isEmptyNow
            ? [EMPTY_SET_VALUE]
            : [];
    const toggle = (value: string) => {
      const next = ticked.includes(value) ? ticked.filter((v) => v !== value) : [...ticked, value];
      if (next.length === 0) return onChange(null);
      if (next.length === 1 && next[0] === EMPTY_SET_VALUE) return onChange({ ...base(field, predicate), condition: "isEmpty" });
      if (offered.includes("in")) return onChange({ ...base(field, predicate), condition: "in", values: next });
      // A field without sets holds one value: the last one ticked.
      onChange({ ...base(field, predicate), condition: "is", value: next[next.length - 1] });
    };
    body = (
      <div role="group" aria-label={L.values} style={{ display: "flex", flexDirection: "column", maxHeight: 236, overflow: "auto" }}>
        {options.map((o) => (
          <Tick
            key={o.value || "(empty)"}
            checked={ticked.includes(o.value)}
            onChange={() => toggle(o.value)}
            label={o.label}
            count={o.count}
          />
        ))}
      </div>
    );
  } else if (kind === "range" || kind === "date") {
    const [low, high] = boundsOf(predicate);
    const inverted = low !== undefined && high !== undefined && (low as number | string) > (high as number | string);
    const set = (which: "low" | "high", v: number | string | undefined) => {
      const next = boundsPredicate(field, predicate, which === "low" ? v : (low as never), which === "high" ? v : (high as never));
      onChange(next);
    };
    body = (
      <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
        <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
          <BoundInput field={field} kind={kind} label={L.atLeast} value={low} upper={false} onChange={(v) => set("low", v)} />
          <span aria-hidden style={{ color: slate[4] }}>
            {L.rangeTo}
          </span>
          <BoundInput field={field} kind={kind} label={L.atMost} value={high} upper onChange={(v) => set("high", v)} />
        </div>
        {kind === "date" && <span style={{ fontSize: 11.5, color: slate[5] }}>{L.dateHint}</span>}
        {inverted && (
          <span role="alert" style={{ fontSize: 12, color: semantic.destructive.text }}>
            {L.invalidRange}
          </span>
        )}
        {emptyTick()}
      </div>
    );
  } else if (kind === "text") {
    const q = predicate?.condition === "contains" && typeof predicate.value === "string" ? predicate.value : "";
    body = (
      <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
        <input
          type="text"
          value={q}
          aria-label={L.containsLabel(field.label)}
          placeholder={L.contains}
          autoComplete="off"
          onChange={(e) => {
            const value = e.target.value;
            onChange(value.trim() ? { ...base(field, predicate), condition: "contains", value } : null);
          }}
          style={inputStyle(Boolean(q.trim()))}
        />
        {emptyTick()}
      </div>
    );
  } else {
    const current = isEmptyNow ? "empty" : predicate?.condition === "is" ? (predicate.value === false ? "no" : "yes") : null;
    const choose = (choice: "yes" | "no" | "empty") => {
      if (current === choice) return onChange(null);
      if (choice === "empty") return toggleEmpty(true);
      onChange({ ...base(field, predicate), condition: "is", value: choice === "yes" });
    };
    body = (
      <div role="group" aria-label={L.values} style={{ display: "flex", flexDirection: "column" }}>
        <Tick checked={current === "yes"} onChange={() => choose("yes")} label={L.yes} />
        <Tick checked={current === "no"} onChange={() => choose("no")} label={L.no} />
        {canBeEmpty && <Tick checked={current === "empty"} onChange={() => choose("empty")} label={L.emptyValue} />}
      </div>
    );
  }

  return (
    <div role="group" aria-labelledby={titleId} onKeyDown={onKeyDown} style={{ display: "flex", flexDirection: "column", gap: 10, width: 264 }}>
      {onBack && (
        <button type="button" onClick={onBack} style={{ ...linkStyle, alignSelf: "flex-start", fontSize: 12 }}>
          ‹ {L.back}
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
              {d === "asc" ? `↑ ${L.sortAscending[sortKind(field)]}` : `↓ ${L.sortDescending[sortKind(field)]}`}
            </button>
          ))}
        </div>
      )}
      {body}
      {(predicate || onHide) && (
        <div style={{ display: "flex", gap: 12, borderTop: `1px solid ${slate[1]}`, paddingTop: 8 }}>
          {predicate && (
            <button type="button" onClick={() => onChange(null)} style={linkStyle}>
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

/** One bound: a number (a CHF amount through `ChfInput`, ui-grid-filters), or a day typed as
 * dd.MM.yyyy or a year. A day that is no day yet (half typed) is not applied. */
function BoundInput({
  field,
  kind,
  label,
  value,
  upper,
  onChange,
}: {
  field: FilterFieldDef;
  kind: "range" | "date";
  label: string;
  value: unknown;
  upper: boolean;
  onChange: (value: number | string | undefined) => void;
}) {
  if (kind === "date") {
    return (
      <DayInput label={label} value={value} upper={upper} onChange={onChange} />
    );
  }
  const shown = typeof value === "number" && Number.isFinite(value) ? value : "";
  const emit = (v: string | number) => onChange(typeof v === "number" && Number.isFinite(v) ? v : undefined);
  const common = { "aria-label": label, placeholder: label, value: shown, onChange: emit, hideControls: true, size: "xs" as const, style: { flex: "1 1 0" } };
  return field.numberFormat === "chf" ? <ChfInput {...common} /> : <NumberInput {...common} thousandSeparator="'" decimalSeparator="." />;
}

function DayInput({ label, value, upper, onChange }: { label: string; value: unknown; upper: boolean; onChange: (value: string | undefined) => void }) {
  // The typed text is kept while it is no day yet; a bound changed from outside («Filter entfernen»,
  // «Nur leere») replaces it.
  const [text, setText] = useState(showDay(value));
  useEffect(() => {
    const day = isValidIsoDay(value) ? value : null;
    setText((current) => (parseEditorDay(current, upper) === day ? current : showDay(value)));
  }, [value, upper]);
  return (
    <input
      type="text"
      aria-label={label}
      placeholder={label}
      autoComplete="off"
      value={text}
      onChange={(e) => {
        const typed = e.target.value;
        setText(typed);
        if (!typed.trim()) return onChange(undefined);
        const day = parseEditorDay(typed, upper);
        if (day) onChange(day);
      }}
      style={{ ...inputStyle(isValidIsoDay(value)), flex: "1 1 0" }}
    />
  );
}

const plainButton: CSSProperties = { border: 0, background: "transparent", padding: 0, cursor: "pointer", display: "flex" };
const linkStyle: CSSProperties = { ...plainButton, color: purple[7], fontWeight: 600, fontSize: 12.5 };

function segmentStyle(on: boolean): CSSProperties {
  return {
    flex: "1 1 0",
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
