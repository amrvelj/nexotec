import { useEffect, useId, useRef, useState } from "react";
import { Pencil, Plus, Trash2 } from "lucide-react";
import { purple, radius, semantic, slate, spacing, white } from "../tokens";
import { ChfInput } from "../format/ChfInput";
import { DateInput, type DateInputLabels } from "../components/DateInput";
import { focusRefusedEntry } from "../components/refusedEntry";
import {
  builderConditionsForField,
  describePredicate,
  hasCompleteValue,
  isEditorOnlyCondition,
  isValidDayCount,
  isValidRange,
  MAX_FILTER_DAYS,
  MIN_FILTER_DAYS,
  takesCalendarDay,
  takesDayCount,
  type FilterConditionLabels,
  type FilterFieldDef,
  type FilterPredicate,
} from "./filterPredicate";

export interface FilterBuilderProps {
  /** Derived from the grid's own column defs (§ Action Bar: "the field
   * list is derived from the grid's own columns") — never a separate,
   * hand-maintained field list that can drift from what the grid shows. */
  fields: FilterFieldDef[];
  predicates: FilterPredicate[];
  onChange: (predicates: FilterPredicate[]) => void;
  /** Live match count before committing a predicate. Omit for a screen
   * with no way yet to count matches for an arbitrary predicate — no
   * module ships a generic filter-count endpoint today, only fixed query
   * parameters (e.g. `/contacts?lifecycleStatus=...`); this stays an
   * open backend gap, not something faked on the frontend. */
  onPreviewCount?: (predicates: FilterPredicate[]) => Promise<number>;
  labels: FilterBuilderLabels;
}

/** Every string the Filter Builder shows or announces, translated by the
 * caller — the kit ships no English of its own (KAN-364), so `tsc` refuses
 * a caller that passes none. The condition names and a saved filter's text
 * come from `FilterConditionLabels` (KAN-415). */
export interface FilterBuilderLabels extends FilterConditionLabels {
  /** The add button's text; the button draws its own "+" icon. */
  addFilter: string;
  save: string;
  cancel: string;
  /** The live count beside the editor row, number formatting included. */
  matchCount: (count: number) => string;
  /** Accessible names of a saved filter's row actions. */
  editFilter: string;
  deleteFilter: string;
  /** The day-count input's accessible name ("Anzahl Tage"). */
  dayCount: string;
  /** Said in place, and Save held back, while the day count is not a whole
   * number from `min` to `max` (KAN-475) — the list endpoints refuse anything
   * else. */
  invalidDayCount: (min: number, max: number) => string;
  /** KAN-461: the calendar-day input's accessible name («Datum»). */
  day: string;
  /** KAN-1045: the calendar-day input's own texts. */
  dateInput: DateInputLabels;
  /** KAN-461: the accessible names of a range's two inputs («von», «bis»). */
  rangeFrom: string;
  rangeTo: string;
  /** Said in place, and Save held back, while a range's lower bound is above its upper one. */
  invalidRange: string;
}

/** A draft Save may commit: every value its condition needs, in a form the
 * endpoint accepts (a day count, a calendar day, a range lower bound first). */
function isCommittable(draft: FilterPredicate): boolean {
  return hasCompleteValue(draft);
}

function defaultPredicateFor(field: FilterFieldDef): FilterPredicate {
  const condition = builderConditionsForField(field)[0];
  return {
    id: crypto.randomUUID(),
    fieldId: field.id,
    type: field.type,
    condition,
    value: field.type === "select" ? field.options?.[0]?.value : field.type === "boolean" ? true : "",
    days: field.type === "date" && takesDayCount(condition) ? 30 : undefined,
  };
}

/**
 * § Action Bar — Filter Builder. "One predicate: field + condition +
 * value." A list of the screen's own custom filters (editable, deletable)
 * plus one inline editor row for adding or editing a single predicate at a
 * time — never a free-text expression box. A field holds one filter
 * (ADR-102): saving one on a field replaces that field's filter, and there
 * is no «duplicate».
 */
export function FilterBuilder({ fields, predicates, onChange, onPreviewCount, labels }: FilterBuilderProps) {
  const L = labels;
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draft, setDraft] = useState<FilterPredicate | null>(null);

  const fieldById = new Map(fields.map((f) => [f.id, f]));

  const startAdd = () => {
    const field = fields[0];
    if (!field) return;
    const predicate = defaultPredicateFor(field);
    setDraft(predicate);
    setEditingId(predicate.id); // not yet in `predicates` — a genuinely new id
  };

  const startEdit = (predicate: FilterPredicate) => {
    setDraft({ ...predicate });
    setEditingId(predicate.id);
  };

  const cancelEdit = () => {
    setDraft(null);
    setEditingId(null);
  };

  // A field holds one filter (ADR-102, Anto 2026-10-26): saving a filter on
  // a field replaces the one already there, in its place.
  const commitDraft = () => {
    if (!draft || !isCommittable(draft)) return;
    const replaced = predicates.find((p) => p.id === draft.id) ?? predicates.find((p) => p.fieldId === draft.fieldId);
    const next = replaced
      ? predicates.map((p) => (p.id === replaced.id ? draft : p))
      : [...predicates, draft];
    onChange(next.filter((p) => p.id === draft.id || p.fieldId !== draft.fieldId));
    cancelEdit();
  };

  const remove = (id: string) => {
    onChange(predicates.filter((p) => p.id !== id));
    if (editingId === id) cancelEdit();
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: spacing.xs }}>
      {predicates.map((predicate) => {
        const field = fieldById.get(predicate.fieldId);
        if (!field) return null; // a field the grid no longer has — silently drops, same as a stale column
        if (editingId === predicate.id && draft) {
          return (
            <PredicateEditorRow
              key={predicate.id}
              fields={fields}
              draft={draft}
              onDraftChange={setDraft}
              onSave={commitDraft}
              onCancel={cancelEdit}
              onPreviewCount={onPreviewCount}
              otherPredicates={predicates.filter((p) => p.id !== predicate.id)}
              labels={L}
            />
          );
        }
        return (
          <div
            key={predicate.id}
            style={{
              display: "flex",
              alignItems: "center",
              gap: spacing.xs,
              padding: `${spacing.xs} ${spacing.sm}`,
              borderRadius: radius.sm,
              border: `1px solid ${slate[2]}`,
              fontSize: 13,
              color: slate[7],
            }}
          >
            <span style={{ flex: 1, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
              {describePredicate(predicate, field, L)}
            </span>
            {/* A set, a day's bounds or «Nur leere» is the one filter editor's (KAN-1204): removable here, not edited. */}
            {!isEditorOnlyCondition(predicate.type, predicate.condition) && (
              <IconButton ariaLabel={L.editFilter} onClick={() => startEdit(predicate)}>
                <Pencil size={14} />
              </IconButton>
            )}
            <IconButton ariaLabel={L.deleteFilter} onClick={() => remove(predicate.id)}>
              <Trash2 size={14} />
            </IconButton>
          </div>
        );
      })}

      {editingId && draft && !predicates.some((p) => p.id === editingId) && (
        <PredicateEditorRow
          fields={fields}
          draft={draft}
          onDraftChange={setDraft}
          onSave={commitDraft}
          onCancel={cancelEdit}
          onPreviewCount={onPreviewCount}
          otherPredicates={predicates}
          labels={L}
        />
      )}

      {!editingId && (
        <button
          type="button"
          onClick={startAdd}
          disabled={fields.length === 0}
          style={{
            display: "flex",
            alignItems: "center",
            gap: 4,
            border: "none",
            background: "none",
            cursor: fields.length === 0 ? "default" : "pointer",
            color: purple[6],
            fontWeight: 600,
            fontSize: 13,
            padding: `${spacing.xs} 0`,
          }}
        >
          <Plus size={14} />
          {L.addFilter}
        </button>
      )}
    </div>
  );
}

function PredicateEditorRow({
  fields,
  draft,
  onDraftChange,
  onSave,
  onCancel,
  onPreviewCount,
  otherPredicates,
  labels,
}: {
  fields: FilterFieldDef[];
  draft: FilterPredicate;
  onDraftChange: (draft: FilterPredicate) => void;
  onSave: () => void;
  onCancel: () => void;
  onPreviewCount?: (predicates: FilterPredicate[]) => Promise<number>;
  otherPredicates: FilterPredicate[];
  labels: Pick<
    FilterBuilderLabels,
    "save" | "cancel" | "matchCount" | "conditions" | "dayCount" | "invalidDayCount" | "day" | "dateInput" | "rangeFrom" | "rangeTo" | "invalidRange"
  >;
}) {
  const rowRef = useRef<HTMLDivElement>(null);
  const [count, setCount] = useState<number | null>(null);
  const field = fields.find((f) => f.id === draft.fieldId);

  useEffect(() => {
    if (!onPreviewCount) return;
    let cancelled = false;
    const timer = setTimeout(() => {
      // The preview counts what saving will leave: the draft replaces its field's filter.
      onPreviewCount([...otherPredicates.filter((p) => p.fieldId !== draft.fieldId), draft]).then((n) => {
        if (!cancelled) setCount(n);
      });
    }, 250);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [draft.fieldId, draft.condition, draft.value, draft.days, draft.valueTo]);

  const changeField = (fieldId: string) => {
    const newField = fields.find((f) => f.id === fieldId);
    if (!newField) return;
    const condition = builderConditionsForField(newField)[0];
    onDraftChange({
      ...draft,
      fieldId,
      type: newField.type,
      condition,
      value: newField.type === "select" ? newField.options?.[0]?.value : newField.type === "boolean" ? true : "",
      days: newField.type === "date" ? 30 : undefined,
    });
  };

  if (!field) return null;

  return (
    <div
      ref={rowRef}
      style={{
        display: "flex",
        flexWrap: "wrap",
        alignItems: "center",
        gap: spacing.xs,
        padding: spacing.sm,
        borderRadius: radius.sm,
        border: `1px solid ${purple[3]}`,
        backgroundColor: purple[0],
      }}
    >
      <select value={draft.fieldId} onChange={(e) => changeField(e.target.value)} style={selectStyle}>
        {fields.map((f) => (
          <option key={f.id} value={f.id}>
            {f.label}
          </option>
        ))}
      </select>

      <select
        value={draft.condition}
        onChange={(e) => {
          const condition = e.target.value;
          // A condition that takes a day count starts at 30 when the draft has none yet.
          const days = field.type === "date" && takesDayCount(condition) && !isValidDayCount(draft.days) ? 30 : draft.days;
          onDraftChange({ ...draft, condition, days });
        }}
        style={selectStyle}
      >
        {builderConditionsForField(field).map((c) => (
          <option key={c} value={c}>
            {labels.conditions[c]}
          </option>
        ))}
      </select>

      <ValueInput key={`${field.id}:${draft.condition}`} field={field} draft={draft} onDraftChange={onDraftChange} labels={labels} />

      {onPreviewCount && (
        <span style={{ fontSize: 12, color: slate[5], fontStyle: count === null ? "italic" : undefined }}>
          {count === null ? "…" : labels.matchCount(count)}
        </span>
      )}

      <div style={{ display: "flex", gap: spacing.xs, marginLeft: "auto" }}>
        <button type="button" onClick={onCancel} style={ghostButtonStyle}>
          {labels.cancel}
        </button>
        <button
          type="button"
          onClick={() => {
            if (!focusRefusedEntry(rowRef.current)) onSave();
          }}
          disabled={!isCommittable(draft)}
          style={{
            ...ghostButtonStyle,
            color: isCommittable(draft) ? purple[7] : slate[4],
            fontWeight: 700,
            cursor: isCommittable(draft) ? "pointer" : "not-allowed",
          }}
        >
          {labels.save}
        </button>
      </div>
    </div>
  );
}

/** The field keeps what is being typed — a partial amount ("0.", "-") is
 * text to Mantine — and the draft gets the number it spells, NaN until it
 * spells one, so the field never clears mid-typing. */
function ChfFilterValue({
  label,
  draft,
  onDraftChange,
  bound = "value",
}: {
  label: string;
  draft: FilterPredicate;
  onDraftChange: (draft: FilterPredicate) => void;
  /** Which of the draft's numbers this input edits — a range's upper bound is `valueTo`. */
  bound?: "value" | "valueTo";
}) {
  const current = draft[bound];
  const [typed, setTyped] = useState<number | string>(typeof current === "number" && Number.isFinite(current) ? current : "");
  return (
    <ChfInput
      size="xs"
      aria-label={label}
      value={typed}
      onChange={(v) => {
        setTyped(v);
        onDraftChange({ ...draft, [bound]: typeof v === "number" ? v : v.trim() === "" ? Number.NaN : Number(v) });
      }}
      w={160}
    />
  );
}

/** A plain number input for one of the draft's numbers (`value`, or a
 * range's `valueTo`). */
function NumberFilterValue({
  label,
  draft,
  onDraftChange,
  bound = "value",
}: {
  label?: string;
  draft: FilterPredicate;
  onDraftChange: (draft: FilterPredicate) => void;
  bound?: "value" | "valueTo";
}) {
  const current = draft[bound];
  return (
    <input
      type="number"
      aria-label={label}
      value={typeof current === "number" && Number.isFinite(current) ? current : ""}
      onChange={(e) => onDraftChange({ ...draft, [bound]: e.target.valueAsNumber })}
      style={inputStyle}
    />
  );
}

/** KAN-461's «zwischen»: two inputs, one predicate — a field holds one
 * filter, ranges included (ADR-102). A lower bound above the upper one is
 * said in place and Save held back. */
function RangeFilterValue({
  field,
  draft,
  onDraftChange,
  labels,
}: {
  field: FilterFieldDef;
  draft: FilterPredicate;
  onDraftChange: (draft: FilterPredicate) => void;
  labels: Pick<FilterBuilderLabels, "rangeFrom" | "rangeTo" | "invalidRange">;
}) {
  const errorId = useId();
  const bothTyped =
    typeof draft.value === "number" && Number.isFinite(draft.value) && typeof draft.valueTo === "number" && Number.isFinite(draft.valueTo);
  const inverted = bothTyped && !isValidRange(draft.value, draft.valueTo);
  const Input = field.numberFormat === "chf" ? ChfFilterValue : NumberFilterValue;
  return (
    <span aria-describedby={inverted ? errorId : undefined} style={{ display: "inline-flex", alignItems: "center", gap: spacing.xs }}>
      <Input label={labels.rangeFrom} draft={draft} onDraftChange={onDraftChange} bound="value" />
      <span aria-hidden>–</span>
      <Input label={labels.rangeTo} draft={draft} onDraftChange={onDraftChange} bound="valueTo" />
      {inverted && (
        <span id={errorId} role="alert" style={{ fontSize: 12, color: semantic.destructive.text }}>
          {labels.invalidRange}
        </span>
      )}
    </span>
  );
}

/** The N-days input keeps what is typed ("", "1.5", "0") so the field never
 * jumps under the user's fingers; the draft gets the number it spells (NaN
 * for an empty field), and an invalid count is said beside the input. */
function DayCountValue({
  draft,
  onDraftChange,
  labels,
}: {
  draft: FilterPredicate;
  onDraftChange: (draft: FilterPredicate) => void;
  labels: Pick<FilterBuilderLabels, "dayCount" | "invalidDayCount">;
}) {
  const [typed, setTyped] = useState(() => (typeof draft.days === "number" && Number.isFinite(draft.days) ? String(draft.days) : ""));
  const errorId = useId();
  const invalid = !isValidDayCount(draft.days);
  return (
    <>
      <input
        type="number"
        min={MIN_FILTER_DAYS}
        max={MAX_FILTER_DAYS}
        step={1}
        aria-label={labels.dayCount}
        aria-invalid={invalid}
        aria-describedby={invalid ? errorId : undefined}
        value={typed}
        onChange={(e) => {
          setTyped(e.target.value);
          onDraftChange({ ...draft, days: e.target.value.trim() === "" ? Number.NaN : Number(e.target.value) });
        }}
        style={{ ...inputStyle, width: 70, borderColor: invalid ? semantic.destructive.border : slate[3] }}
      />
      {invalid && (
        <span id={errorId} role="alert" style={{ fontSize: 12, color: semantic.destructive.text }}>
          {labels.invalidDayCount(MIN_FILTER_DAYS, MAX_FILTER_DAYS)}
        </span>
      )}
    </>
  );
}

function ValueInput({
  field,
  draft,
  onDraftChange,
  labels,
}: {
  field: FilterFieldDef;
  draft: FilterPredicate;
  onDraftChange: (draft: FilterPredicate) => void;
  labels: Pick<FilterBuilderLabels, "dayCount" | "invalidDayCount" | "day" | "dateInput" | "rangeFrom" | "rangeTo" | "invalidRange">;
}) {
  if (field.type === "select") {
    return (
      <select value={String(draft.value ?? "")} onChange={(e) => onDraftChange({ ...draft, value: e.target.value })} style={selectStyle}>
        {(field.options ?? []).map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    );
  }
  if (field.type === "boolean") {
    return null; // the condition itself ("is") plus the field label already say everything — see describePredicate
  }
  if (field.type === "number" && draft.condition === "between") {
    return <RangeFilterValue field={field} draft={draft} onDraftChange={onDraftChange} labels={labels} />;
  }
  if (field.type === "number" && field.numberFormat === "chf") {
    // ADR-076 (KAN-168, KAN-454): a CHF amount is typed into the kit's
    // ChfInput — «CHF 40'000.00», the same figure the saved filter's text
    // shows (KAN-421). It still stores a plain number; an emptied field
    // stores NaN, as the bare input's valueAsNumber does.
    return <ChfFilterValue key={field.id} label={field.label} draft={draft} onDraftChange={onDraftChange} />;
  }
  if (field.type === "number") {
    return <NumberFilterValue draft={draft} onDraftChange={onDraftChange} />;
  }
  if (field.type === "date") {
    if (takesDayCount(draft.condition)) {
      // KAN-475: refused in place — a fraction, a negative count or past
      // MAX_FILTER_DAYS would reach the endpoint as a 422 and show the
      // grid's error state.
      return <DayCountValue key={`${field.id}:${draft.condition}`} draft={draft} onDraftChange={onDraftChange} labels={labels} />;
    }
    if (takesCalendarDay(draft.condition)) {
      // KAN-461: «am», «vor», «nach» a calendar day, as YYYY-MM-DD.
      return (
        <DateInput
          size="xs"
          w={150}
          aria-label={labels.day}
          labels={labels.dateInput}
          value={typeof draft.value === "string" ? draft.value : ""}
          onChange={(value) => onDraftChange({ ...draft, value })}
          // «Save» waits for a day (`isCommittable`), and this row sits in a popover.
          onReadable={(value) => onDraftChange({ ...draft, value })}
          calendarInPlace
        />
      );
    }
    return null; // today/thisWeek/thisMonth/thisYear carry no free value
  }
  return (
    <input
      type="text"
      value={typeof draft.value === "string" ? draft.value : ""}
      onChange={(e) => onDraftChange({ ...draft, value: e.target.value })}
      style={inputStyle}
    />
  );
}

function IconButton({ children, ariaLabel, onClick }: { children: React.ReactNode; ariaLabel: string; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={ariaLabel}
      style={{ border: "none", background: "none", cursor: "pointer", color: slate[4], display: "flex" }}
    >
      {children}
    </button>
  );
}

const selectStyle: React.CSSProperties = {
  border: `1px solid ${slate[3]}`,
  borderRadius: radius.sm,
  padding: "4px 6px",
  fontSize: 13,
  background: white,
};

const inputStyle: React.CSSProperties = {
  border: `1px solid ${slate[3]}`,
  borderRadius: radius.sm,
  padding: "4px 6px",
  fontSize: 13,
  width: 120,
};

const ghostButtonStyle: React.CSSProperties = {
  border: "none",
  background: "none",
  cursor: "pointer",
  fontSize: 13,
  color: slate[6],
  padding: "4px 8px",
};
