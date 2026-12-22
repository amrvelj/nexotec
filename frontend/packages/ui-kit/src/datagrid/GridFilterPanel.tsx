import { useEffect, useRef, useState, type ReactNode } from "react";
import { purple, radius, slate } from "../tokens";
import { describePredicate, type FilterConditionLabels, type FilterFieldDef, type FilterPredicate } from "./filterPredicate";
import type { GridFilterChip } from "./GridToolbar";

export interface GridFilterPanelProps {
  /** The fields to filter by, in the list's order. */
  fields: FilterFieldDef[];
  /** The filters set: a field holding one is marked ● (ADR-102: one per field). */
  predicates: FilterPredicate[];
  /** The one filter editor for a field (the caller's `FilterEditor`, wired as on the heading), with
   * «‹ Alle Felder» back to this list and the panel's close. */
  renderEditor: (fieldId: string, nav: { onBack: () => void; onClose: () => void }) => ReactNode;
  /** Closes «Filter»'s popover. */
  onClose: () => void;
  /** The field whose editor shows first (a chip clicked, `GridToolbar` hands it); omitted: the list. */
  initialFieldId?: string | null;
  labels: GridFilterPanelLabels;
}

/** The panel's strings, translated by the caller (KAN-364). */
export interface GridFilterPanelLabels {
  /** The list's heading — «Filtern nach». */
  filterBy: string;
  /** A filtered field read out — «Status, gefiltert». */
  filtered: (field: string) => string;
}

/**
 * «Filter»'s panel (ADR-377 (2); KAN-1204, UIR-01 PR 3d): the fields to filter by under «Filtern
 * nach», a ● beside each one holding a filter; picking one opens the same filter editor as its
 * column heading, with «‹ Alle Felder» back, which returns the focus to the field picked. Passed as
 * `GridToolbar`'s `filter.panel`.
 */
export function GridFilterPanel({ fields, predicates, renderEditor, onClose, initialFieldId, labels: L }: GridFilterPanelProps) {
  const [picked, setPicked] = useState<string | null>(initialFieldId ?? null);
  const listRef = useRef<HTMLDivElement>(null);
  const returnTo = useRef<string | null>(null);
  useEffect(() => {
    if (picked !== null || returnTo.current === null) return;
    listRef.current?.querySelector<HTMLButtonElement>(`[data-filter-field="${CSS.escape(returnTo.current)}"]`)?.focus();
    returnTo.current = null;
  }, [picked]);

  if (picked !== null && fields.some((f) => f.id === picked)) {
    return (
      <>
        {renderEditor(picked, {
          onBack: () => {
            returnTo.current = picked;
            setPicked(null);
          },
          onClose,
        })}
      </>
    );
  }
  const filtered = new Set(predicates.map((p) => p.fieldId));
  return (
    <div ref={listRef} role="group" aria-label={L.filterBy} style={{ display: "flex", flexDirection: "column", maxHeight: 420, overflowY: "auto" }}>
      <div
        aria-hidden="true"
        style={{ fontSize: 11, letterSpacing: "0.4px", textTransform: "uppercase", color: slate[5], fontWeight: 600, padding: "4px 8px 6px" }}
      >
        {L.filterBy}
      </div>
      {fields.map((field) => (
        <button
          key={field.id}
          type="button"
          data-filter-field={field.id}
          className="dg-filter-field"
          aria-label={filtered.has(field.id) ? L.filtered(field.label) : undefined}
          onClick={() => setPicked(field.id)}
          style={{
            display: "flex",
            width: "100%",
            alignItems: "center",
            gap: 8,
            border: 0,
            background: "transparent",
            borderRadius: radius.sm,
            padding: "5px 8px",
            fontSize: 13,
            color: slate[9],
            textAlign: "left",
            cursor: "pointer",
          }}
        >
          <span style={{ flex: "1 1 auto" }}>{field.label}</span>
          {filtered.has(field.id) && (
            <span aria-hidden="true" style={{ color: purple[6], fontSize: 10 }}>
              ●
            </span>
          )}
        </button>
      ))}
    </div>
  );
}

/** The chips line's chips (`GridToolbar`'s `filter.chips`): one per filter set on a field the grid
 * offers, in the fields' order, its text `describePredicate`'s in the user's words. */
export function gridFilterChips(
  predicates: FilterPredicate[],
  fields: FilterFieldDef[],
  conditionLabels: FilterConditionLabels,
  onRemove: (fieldId: string) => void,
): GridFilterChip[] {
  return fields.flatMap((field) => {
    const predicate = predicates.find((p) => p.fieldId === field.id);
    return predicate
      ? [{ fieldId: field.id, label: describePredicate(predicate, field, conditionLabels), field: field.label, onRemove: () => onRemove(field.id) }]
      : [];
  });
}
