import { useId, type ReactNode } from "react";
import { Anchor, Button } from "@mantine/core";
import { ChevronDown, ChevronRight } from "lucide-react";
import { radius, semantic, slate, spacing, typography, white } from "../tokens";

export interface OpenPointAction {
  label: string;
  onClick: () => void;
  /** Its request (or the one it waits for) is in flight. A step is never disabled
   * (ADR-400 (3)): a point a step cannot be taken on leaves the step out. */
  loading?: boolean;
}

export interface OpenPoint {
  /** A stable name for the row (`data-open-point`). */
  id: string;
  /** Bold, and the folded header's name for the point. */
  title: string;
  /** One line under the title. */
  description?: string;
  /** Whatever else the row holds under its description (chips, a note, a message). */
  content?: ReactNode;
  /** The point's step, right of it. Absent (a role that may not take it): the point stays, without a button. */
  action?: OpenPointAction;
}

export interface OpenPointsBoxProps {
  /** «3 offene Punkte», translated and counted by the caller. */
  title: string;
  /** Whether the rows show; the caller keeps the choice. */
  open: boolean;
  onToggle: () => void;
  /** The toggle's text for the state it is in («Zuklappen» while open, «Aufklappen» while folded). */
  toggleLabel: string;
  /** In their fixed order; the first one with a step has the filled one. */
  points: OpenPoint[];
  /** Every step outline: the page's one filled button is elsewhere for now (a form open above the box). */
  noFilledStep?: boolean;
}

/**
 * ADR-400 (KAN-1265 PR 2) — what a record still needs, at the top of its page,
 * each point with its step: an amber card whose header folds the rows away.
 * Folded, the header names the points in one line and the rows leave the
 * accessibility tree. Unlike `FoldableSection` (a form's section, its title
 * the button, never kept), the toggle is its own link-styled button and the
 * caller keeps the open state (a user preference). The first step in the box
 * is filled, every other one outline: one primary per box.
 */
export function OpenPointsBox({ title, open, onToggle, toggleLabel, points, noFilledStep = false }: OpenPointsBoxProps) {
  const titleId = useId();
  const rowsId = useId();
  const Chevron = open ? ChevronDown : ChevronRight;
  const filled = noFilledStep ? undefined : points.find((point) => point.action)?.id;
  return (
    <section
      aria-labelledby={titleId}
      data-open-points-box
      style={{
        display: "flex",
        flexDirection: "column",
        overflow: "hidden",
        borderRadius: radius.lg,
        border: `1px solid ${semantic.warning.border}`,
        backgroundColor: semantic.warning.surface,
      }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: spacing.sm, padding: `${spacing.sm} ${spacing.lg}` }}>
        <Chevron size={16} aria-hidden="true" color={semantic.warning.ink} style={{ flex: "0 0 auto" }} />
        <div style={{ flex: "1 1 auto", minWidth: 0, display: "flex", alignItems: "baseline", gap: spacing.sm, flexWrap: "wrap" }}>
          <h2
            id={titleId}
            style={{ margin: 0, fontSize: typography.sectionTitle.size, fontWeight: typography.sectionTitle.weight, color: semantic.warning.ink }}
          >
            {title}
          </h2>
          {!open && (
            <span data-open-points-summary style={{ fontSize: typography.secondary.size, color: slate[6] }}>
              {points.map((point) => point.title).join(" · ")}
            </span>
          )}
        </div>
        <Anchor component="button" type="button" fz="sm" fw={600} onClick={onToggle} aria-expanded={open} aria-controls={rowsId}>
          {toggleLabel}
        </Anchor>
      </div>
      <div id={rowsId} hidden={!open} style={{ backgroundColor: white }}>
        {points.map((point) => (
          <div
            key={point.id}
            data-open-point={point.id}
            style={{
              display: "flex",
              alignItems: "center",
              flexWrap: "wrap",
              gap: spacing.md,
              padding: `${spacing.md} ${spacing.lg}`,
              borderTop: `1px solid ${semantic.warning.border}`,
            }}
          >
            <div style={{ flex: "1 1 300px", minWidth: 0, display: "flex", flexDirection: "column", gap: spacing.xs }}>
              <div style={{ fontSize: typography.bodyStrong.size, fontWeight: typography.bodyStrong.weight, color: slate[9] }}>{point.title}</div>
              {point.description && <div style={{ fontSize: typography.secondary.size, color: slate[6] }}>{point.description}</div>}
              {point.content}
            </div>
            {point.action && <StepButton action={point.action} variant={point.id === filled ? "filled" : "outline"} />}
          </div>
        ))}
      </div>
    </section>
  );
}

export interface OpenPointsDoneProps {
  /** «Keine offenen Punkte. …», translated by the caller. */
  text: string;
  /** The next step once nothing is open (filled); absent where it may not be taken. */
  action?: OpenPointAction;
  /** The step outline: the page's one filled button is elsewhere for now. */
  noFilledStep?: boolean;
}

/** ADR-400 (KAN-1265 PR 2) — in place of the box when no point is open: a green line that does not fold. */
export function OpenPointsDone({ text, action, noFilledStep = false }: OpenPointsDoneProps) {
  return (
    <div
      role="status"
      data-open-points-done
      style={{
        display: "flex",
        alignItems: "center",
        flexWrap: "wrap",
        gap: spacing.md,
        padding: `${spacing.sm} ${spacing.lg}`,
        borderRadius: radius.lg,
        border: `1px solid ${semantic.success.border}`,
        backgroundColor: semantic.success.surface,
        color: semantic.success.ink,
      }}
    >
      <span style={{ flex: "1 1 300px", fontSize: typography.body.size }}>{text}</span>
      {action && <StepButton action={action} variant={noFilledStep ? "outline" : "filled"} />}
    </div>
  );
}

export interface OpenPointsNoteProps {
  /** The note, translated by the caller («Wird nicht inseriert (Peter Keller, heute).»). */
  text: ReactNode;
  /** A link-styled step beside the text («Rückgängig»); absent where it may not be taken. */
  link?: { label: string; onClick: () => void };
  /** Whatever else the note holds under its text (a refusal, a message). */
  children?: ReactNode;
}

/**
 * KAN-1265 PR 6 — beside the box (or before the done line): a neutral, slate
 * line for a choice the record carries that is no open point, with its own
 * link to take it back («Wird nicht inseriert … · Rückgängig»; later «Auf
 * AutoScout24 seit … · Inserat zurückziehen»). It does not fold and has no
 * filled step: the box keeps the page's one primary.
 */
export function OpenPointsNote({ text, link, children }: OpenPointsNoteProps) {
  return (
    <div
      role="status"
      data-open-points-note
      style={{
        display: "flex",
        flexDirection: "column",
        gap: spacing.xs,
        padding: `${spacing.sm} ${spacing.lg}`,
        borderRadius: radius.lg,
        border: `1px solid ${slate[2]}`,
        backgroundColor: white,
      }}
    >
      <div style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: spacing.md }}>
        <span style={{ flex: "1 1 300px", fontSize: typography.body.size, color: slate[9] }}>{text}</span>
        {link && (
          <Anchor component="button" type="button" fz="sm" fw={600} onClick={link.onClick}>
            {link.label}
          </Anchor>
        )}
      </div>
      {children}
    </div>
  );
}

function StepButton({ action, variant }: { action: OpenPointAction; variant: "filled" | "outline" }) {
  return (
    <Button variant={variant} color="violet" size="sm" onClick={action.onClick} loading={action.loading}>
      {action.label}
    </Button>
  );
}
