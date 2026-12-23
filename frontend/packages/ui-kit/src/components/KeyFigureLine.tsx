import { Fragment } from "react";
import { slate, spacing } from "../tokens";
import type { Stat } from "./StatRow";

export interface KeyFigureLineProps {
  /** The figures, in order: a label and its value («Fahrzeuge 30»). */
  figures: Stat[];
  /** The line's accessible name, translated by the caller — «Kennzahlen». */
  label: string;
}

/**
 * The key figures above a list, one line (ADR-377 (1): «the key figures of Stock»; KAN-1205,
 * UIR-02): «Fahrzeuge 30 · Lagerwert CHF … · Preise CHF … · Ø Tage 51 · Über 120 T. 4». It wraps
 * on a narrow window rather than scroll. The caller folds it away from «Ansicht» (a
 * `GridToolbarSwitch`) and keeps the choice per user; the kit ships no text of its own.
 */
export function KeyFigureLine({ figures, label }: KeyFigureLineProps) {
  return (
    <div
      role="group"
      aria-label={label}
      data-key-figures
      style={{ display: "flex", flexWrap: "wrap", alignItems: "baseline", columnGap: spacing.sm, rowGap: 4, fontSize: 13, color: slate[6] }}
    >
      {figures.map((figure, i) => (
        <Fragment key={figure.label}>
          {i > 0 && (
            <span aria-hidden="true" style={{ color: slate[3] }}>
              ·
            </span>
          )}
          <span>
            {figure.label}{" "}
            <strong style={{ fontWeight: 700, color: slate[9] }}>{figure.value}</strong>
          </span>
        </Fragment>
      ))}
    </div>
  );
}
