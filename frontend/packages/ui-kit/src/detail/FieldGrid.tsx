import type { ReactNode } from "react";
import { spacing } from "../tokens";

/** KAN-923 — the narrowest a field may get in a `FieldGrid` (Anto: «at
 * least about 200 px»): «Hubraum» and its input never wrap. */
export const FIELD_GRID_MIN_COLUMN_WIDTH = 200;

export interface FieldGridProps {
  children: ReactNode;
  /** The narrowest column in px; defaults to `FIELD_GRID_MIN_COLUMN_WIDTH`. */
  minColumnWidth?: number;
}

/**
 * KAN-923 (Anto, 2026-12-08, option 1) — fields side by side, as many
 * columns as fit while each keeps at least `minColumnWidth`: more columns at
 * full width, fewer in a narrower pane, never a field squeezed below its
 * width (the wrapped labels and broken baselines this replaces). Columns
 * that are not needed stay empty (`auto-fill`), so a short section keeps its
 * fields at the width of a long one. Fields line up at their top edge; a
 * label that cannot wrap keeps every input on one line. A child spanning
 * the whole row sets `gridColumn: "1 / -1"` itself.
 */
export function FieldGrid({ children, minColumnWidth = FIELD_GRID_MIN_COLUMN_WIDTH }: FieldGridProps) {
  return (
    <div
      data-field-grid=""
      style={{
        display: "grid",
        gridTemplateColumns: `repeat(auto-fill, minmax(${minColumnWidth}px, 1fr))`,
        alignItems: "start",
        rowGap: spacing.md,
        columnGap: spacing.lg,
      }}
    >
      {children}
    </div>
  );
}
