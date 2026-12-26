import type { ReactNode } from "react";
import { Check } from "lucide-react";
import { purple, radius, slate, spacing, typography, white } from "../tokens";
import "./progressLine.css";

/** Where a step stands: reached, the one the record is at, or still open. Each step carries its own
 * state — a later one may be reached while an earlier one is not. */
export type ProgressStepState = "done" | "current" | "open";

export interface ProgressStep {
  id: string;
  /** The step's name, translated by the caller. */
  label: string;
  state: ProgressStepState;
  /** The state in words, translated by the caller. Not drawn (the dot says it): it is what a
   * screen reader hears after the name. */
  stateLabel: string;
}

export interface ProgressLineProps {
  /** What the line is about («Stand des Auftrags»), for a screen reader. */
  label: string;
  steps: ProgressStep[];
  /** The record's road ended early (cancelled, not come): the whole line is grey. */
  muted?: boolean;
  /** The badge of the state that ended it, beside the line. */
  badge?: ReactNode;
}

const DOT = "22px";

/** The least width of a step: its name under the dot, the longest single word («Rechnungsbereit»)
 * whole. Seven steps then stand on one line from a 1024 px window up. */
const STEP_MIN = "121px";

function StepDot({ index, state, muted }: { index: number; state: ProgressStepState; muted: boolean }) {
  const done = state === "done";
  const current = state === "current";
  const fill = done ? (muted ? slate[4] : purple[6]) : current ? purple[1] : slate[1];
  return (
    <span
      aria-hidden="true"
      data-step-dot=""
      style={{
        flex: "0 0 auto",
        width: DOT,
        height: DOT,
        borderRadius: radius.full,
        display: "inline-flex",
        alignItems: "center",
        justifyContent: "center",
        background: fill,
        color: done ? white : current ? purple[7] : slate[5],
        fontSize: typography.badge.size,
        fontWeight: typography.microLabel.weight,
      }}
    >
      {done ? <Check size={14} strokeWidth={3} /> : index + 1}
    </span>
  );
}

/** Read by a screen reader, not drawn. */
const spokenOnly = {
  position: "absolute",
  width: 1,
  height: 1,
  overflow: "hidden",
  clipPath: "inset(50%)",
  whiteSpace: "nowrap",
} as const;

/**
 * KAN-1266 (ADR-380 (9), Anto 22. and 23.12.2026): the road of a record as one line of steps under
 * its header — a tick on every step that really happened, the first one that did not marked as the
 * current one. It shows and does nothing: the step that is due is the header's button (ADR-061).
 * Unlike `ProcessParts` (the parts of a process, in any order, each a jump) the steps have an order
 * and a current one.
 */
export function ProgressLine({ label, steps, muted = false, badge }: ProgressLineProps) {
  return (
    <div data-muted={muted ? "true" : undefined} style={{ display: "flex", flexDirection: "column", alignItems: "flex-start", gap: spacing.sm }}>
      {badge}
      <ol
        aria-label={label}
        style={{
          display: "grid",
          // Equally wide, also on a second row where the window is too narrow for one.
          gridTemplateColumns: `repeat(auto-fit, minmax(${STEP_MIN}, 1fr))`,
          gap: spacing.xs,
          width: "100%",
          margin: 0,
          padding: 0,
          listStyle: "none",
        }}
      >
        {steps.map((step, index) => {
          const current = step.state === "current";
          return (
            <li
              key={step.id}
              className="progress-step"
              data-step={step.id}
              data-step-state={step.state}
              aria-current={current ? "step" : undefined}
              style={{
                position: "relative",
                display: "flex",
                border: `1px solid ${current ? purple[6] : slate[2]}`,
                // The current step's second pixel is drawn inside, so the tile keeps its size.
                boxShadow: current ? `inset 0 0 0 1px ${purple[6]}` : undefined,
                borderRadius: radius.lg,
                background: muted ? slate[0] : white,
              }}
            >
              <div className="progress-step-body" style={{ flex: 1, minWidth: 0, display: "flex" }}>
                <StepDot index={index} state={step.state} muted={muted} />
                <span
                  data-step-name=""
                  style={{
                    minWidth: 0,
                    fontSize: typography.label.size,
                    fontWeight: typography.label.weight,
                    color: muted || step.state === "open" ? slate[5] : slate[9],
                  }}
                >
                  {step.label}
                </span>
                <span style={spokenOnly}>{step.stateLabel}</span>
              </div>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
