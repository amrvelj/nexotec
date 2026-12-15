import { useEffect, useId, useState, type KeyboardEvent, type ReactNode } from "react";
import { Loader, Paper, Table, Text, TextInput } from "@mantine/core";
import { purple } from "../tokens";

/** One column of the hit table: what a hit shows there, and how the cell sits. */
export interface SearchPickerColumn<T> {
  key: string;
  /** The cell's content; `picked` is true for the hit the caller marks as the chosen one. */
  render: (hit: T, picked: boolean) => ReactNode;
  /** A number, a code: set in mono, as the kit's `Picker` sets an identifier. */
  mono?: boolean;
  /** A secondary fact (a unit): dimmed. */
  dimmed?: boolean;
  /** A figure (a price): right-aligned and never wrapped. */
  numeric?: boolean;
}

export interface SearchPickerProps<T> {
  /** The search field's visible label — translated by the caller; the kit ships no string. */
  label: string;
  placeholder?: string;
  required?: boolean;
  /** What is typed. The caller debounces it and runs the search — the picker never fetches. */
  query: string;
  onQueryChange: (query: string) => void;
  /** The hits of the last search answered, in the server's order (the picker never ranks or filters). */
  hits: readonly T[];
  hitKey: (hit: T) => string;
  columns: readonly SearchPickerColumn<T>[];
  onPick: (hit: T) => void;
  /** The key of the hit already picked, when the table stays open after a pick; marks its row. */
  pickedKey?: string | null;
  /** A search is under way: a small loader in the field. */
  searching?: boolean;
  /** True once a search for the current term has answered; with no hits, `emptyLabel` shows. */
  answered: boolean;
  /** Said when an answered search found nothing — translated by the caller. */
  emptyLabel: string;
  /** The field's error: the search failed, or the form says a hit is still missing. */
  error?: ReactNode;
  /** The hit table's height before it scrolls, in px. */
  maxHeight?: number;
  autoFocus?: boolean;
  /** Names the hit table for tests. */
  hitsTestId?: string;
}

/**
 * KAN-1142 (ADR-360) — the form field that picks one record from a server search: type, pause, pick a hit
 * from a short table. The caller supplies the label, the columns, the hits and every string; the
 * kit's `Picker` stays the ranked list of a «which contact? / which vehicle?» dialog with its
 * create path. Here there is no create path — the record is created in its own module — and the
 * hits are table rows with as many columns as the caller needs (number, name, unit, a price).
 *
 * KAN-1155 — the keyboard: ↓/↑ in the field move through the hits (the active one is shaded and
 * named by `aria-activedescendant`), Enter picks the active hit and does not submit the
 * surrounding form. With no active hit Enter stays the field's (the form's implicit submit), and
 * ⌘↵ / Ctrl+↵ is never taken: it reaches the dialog's `submitShortcut`. A new list of hits starts
 * with none active.
 */
export function SearchPicker<T>({
  label,
  placeholder,
  required,
  query,
  onQueryChange,
  hits,
  hitKey,
  columns,
  onPick,
  pickedKey,
  searching = false,
  answered,
  emptyLabel,
  error,
  maxHeight = 240,
  autoFocus = true,
  hitsTestId,
}: SearchPickerProps<T>) {
  const rowIdPrefix = useId();
  const [activeIndex, setActiveIndex] = useState(-1);

  useEffect(() => {
    setActiveIndex(-1);
  }, [hits]);

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (hits.length === 0 || event.metaKey || event.ctrlKey || event.altKey) return;
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActiveIndex((i) => Math.min(i + 1, hits.length - 1));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActiveIndex((i) => Math.max(i - 1, 0));
    } else if (event.key === "Enter") {
      const hit = hits[activeIndex];
      if (!hit) return;
      // The form's implicit submit is Enter's default in a field: picking replaces it.
      event.preventDefault();
      onPick(hit);
    }
  };
  const activeHit = activeIndex >= 0 ? hits[activeIndex] : undefined;
  const rowId = (key: string) => `${rowIdPrefix}-hit-${key}`;

  return (
    <>
      <TextInput
        label={label}
        placeholder={placeholder}
        required={required}
        value={query}
        onChange={(event) => onQueryChange(event.currentTarget.value)}
        onKeyDown={onKeyDown}
        // The hit table is the element the field controls, so the active row it names is announced.
        aria-controls={hits.length > 0 ? `${rowIdPrefix}-hits` : undefined}
        aria-activedescendant={activeHit ? rowId(hitKey(activeHit)) : undefined}
        rightSection={searching ? <Loader size="xs" /> : null}
        error={error}
        // KAN-946: a Modal's focus trap honours only the marker.
        data-autofocus={autoFocus || undefined}
      />
      {answered && hits.length === 0 && (
        <Text size="xs" c="dimmed">
          {emptyLabel}
        </Text>
      )}
      {hits.length > 0 && (
        <Paper withBorder radius="sm" mah={maxHeight} style={{ overflowY: "auto" }}>
          <Table highlightOnHover verticalSpacing={6} data-testid={hitsTestId} id={`${rowIdPrefix}-hits`}>
            <Table.Tbody>
              {hits.map((hit, index) => {
                const key = hitKey(hit);
                const picked = pickedKey != null && pickedKey === key;
                const active = index === activeIndex;
                return (
                  <Table.Tr
                    key={key}
                    id={rowId(key)}
                    onClick={() => onPick(hit)}
                    style={{ cursor: "pointer", backgroundColor: active ? purple[0] : undefined }}
                    data-active={active || undefined}
                    aria-selected={pickedKey === undefined ? undefined : picked}
                  >
                    {columns.map((column) => (
                      <Table.Td
                        key={column.key}
                        ff={column.mono ? "monospace" : undefined}
                        c={column.dimmed ? "dimmed" : undefined}
                        ta={column.numeric ? "right" : undefined}
                        style={column.numeric ? { whiteSpace: "nowrap" } : undefined}
                      >
                        {column.render(hit, picked)}
                      </Table.Td>
                    ))}
                  </Table.Tr>
                );
              })}
            </Table.Tbody>
          </Table>
        </Paper>
      )}
    </>
  );
}
