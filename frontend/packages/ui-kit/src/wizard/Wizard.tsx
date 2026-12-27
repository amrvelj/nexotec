import { useEffect, useLayoutEffect, useRef, useState, type ReactNode, type RefObject } from "react";
import { Check } from "lucide-react";
import { Button, Group, Tooltip } from "@mantine/core";
import { purple, radius, semantic, slate, spacing, typography, white } from "../tokens";
import { VISUALLY_HIDDEN } from "../components/FieldHint";
import { useHoldWhileSending } from "../components/holdWhileSending";
import { focusRefusedEntry } from "../components/refusedEntry";
import { submitShortcut } from "../components/submitShortcut";
import { StickyActionFooter, type ProcessNotReady } from "../components/StickyActionFooter";
import type { WizardStep } from "./types";

export interface WizardProps {
  steps: WizardStep[];
  activeIndex: number;
  children: ReactNode;
  onBack: () => void;
  onNext: () => void;
  onCancel: () => void;
  /** All four footer-button labels are caller-supplied and required so the
   * app layer owns translation — ui-kit carries no i18n runtime and ships no
   * string of its own (KAN-422; same contract as FormDialog's
   * submitLabel/cancelLabel). */
  nextLabel: string;
  submitLabel: string;
  backLabel: string;
  cancelLabel: string;
  nextDisabled?: boolean;
  /** The request is on its way: «Abbrechen» waits for the answer, as every dialog's does (KAN-1700,
   * `useHoldWhileSending`). A dialog around the wizard holds its own ✕ and Escape. */
  submitting?: boolean;
  error?: ReactNode;
  /** ADR-378, KAN-1208: a guide that is a process on a page (not in a dialog) draws its actions in
   * the kit's process bar — `cancelLabel` at the left as the way out, the words, «Zurück» and
   * «Weiter», and the main act (`submitLabel`) on every step at the far right, pale until
   * `notReady` is null (Anto, 21.12.2026). Without it the wizard keeps its dialog footer. */
  process?: WizardProcess;
}

export interface WizardProcess {
  /** What still stands in the way of the main act, over all the steps; `null` once nothing does. */
  notReady: ProcessNotReady | null;
  /** The main act, once ready (from any step). */
  onSubmit: () => void;
  /** Pressed too early: take the user to what is missing (its step). */
  onNotReady: () => void;
}

// The step's first control in document order: a field, or a choice (a step of tiles).
const FIRST_FIELD = [
  'input:not([type="hidden"]):not([disabled])',
  "select:not([disabled])",
  "textarea:not([disabled])",
  "button:not([disabled])",
].join(", ");

// The step line's fixed widths beside the names, in px; the drawing below takes the two gaps from
// their tokens. e2e-layout/wizardStepLine.layout.ts holds the sum against the real drawing.
const CIRCLE = 24;
const NAME_GAP = 8; // --sp-sm, circle to name
const LINE_MARGIN = 14; // --sp-md, each side of a joining line

/** Whether every step's name fits on one line in the width the step line has. Measured on the names
 * themselves, which stay in the page in both forms, so it holds in every language and comes back
 * when there is room. A line not laid out (hidden, jsdom: width 0) counts as fitting. */
function useNamesFit(lineRef: RefObject<HTMLOListElement | null>, steps: WizardStep[]): boolean {
  const [fit, setFit] = useState(true);
  const labels = steps.map((step) => step.label).join("\n");
  useLayoutEffect(() => {
    const line = lineRef.current;
    if (!line) return;
    const names = Array.from(line.querySelectorAll<HTMLElement>("[data-step-name]"));
    const fixed = names.length * (CIRCLE + NAME_GAP) + (names.length - 1) * 2 * LINE_MARGIN;
    const measure = () => {
      const available = line.getBoundingClientRect().width;
      const needed = names.reduce((sum, name) => sum + name.getBoundingClientRect().width, fixed);
      setFit(available === 0 || needed <= available);
    };
    measure();
    if (typeof ResizeObserver === "undefined") return;
    // The names too: they change width when the app's font arrives after the first paint.
    const observer = new ResizeObserver(measure);
    observer.observe(line);
    names.forEach((name) => observer.observe(name));
    return () => observer.disconnect();
  }, [lineRef, labels]);
  return fit;
}

/**
 * The numbered step header (KAN-1290; Anto, 25.12.2026). When all names fit on one line, each
 * stands beside its circle. When they do not, the line holds the circles alone and the current
 * step's full name stands under them, never cut; every circle then names its step in a tooltip.
 * Assistive technology reads every name in both forms, and which step is the current one.
 */
function StepLine({ steps, activeIndex }: Pick<WizardProps, "steps" | "activeIndex">) {
  const lineRef = useRef<HTMLOListElement>(null);
  const namesFit = useNamesFit(lineRef, steps);
  const nameStyle = { fontSize: typography.bodyStrong.size, fontWeight: typography.bodyStrong.weight };

  return (
    <div>
      <ol ref={lineRef} data-step-line style={{ display: "flex", alignItems: "center", listStyle: "none", margin: 0, padding: 0 }}>
        {steps.map((step, index) => {
          const isCompleted = index < activeIndex;
          const isActive = index === activeIndex;
          const circleColor = isCompleted || isActive ? purple[6] : "transparent";
          const circleBorder = isCompleted || isActive ? purple[6] : slate[3];
          const textColor = isCompleted || isActive ? slate[9] : slate[4];

          return (
            <li
              key={step.id}
              aria-current={isActive ? "step" : undefined}
              style={{ display: "flex", alignItems: "center", flex: index < steps.length - 1 ? 1 : undefined }}
            >
              <div style={{ position: "relative", display: "flex", alignItems: "center", gap: spacing.sm, flexShrink: 0 }}>
                <Tooltip label={step.label} disabled={namesFit} withArrow events={{ hover: true, focus: false, touch: true }}>
                  <div
                    aria-hidden="true"
                    data-step-circle
                    style={{
                      width: CIRCLE,
                      height: CIRCLE,
                      borderRadius: radius.full,
                      border: `1.5px solid ${circleBorder}`,
                      backgroundColor: circleColor,
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "center",
                      flexShrink: 0,
                      fontSize: 12,
                      fontWeight: 700,
                      color: isCompleted || isActive ? white : slate[4],
                    }}
                  >
                    {isCompleted ? <Check size={14} /> : index + 1}
                  </div>
                </Tooltip>
                <span style={namesFit ? { display: "flex" } : VISUALLY_HIDDEN}>
                  <span data-step-name style={{ ...nameStyle, display: "inline-block", color: textColor, whiteSpace: "nowrap" }}>
                    {step.label}
                  </span>
                </span>
              </div>
              {index < steps.length - 1 && (
                <div
                  aria-hidden="true"
                  style={{
                    flex: 1,
                    height: 1.5,
                    backgroundColor: isCompleted ? purple[6] : slate[2],
                    margin: `0 ${namesFit ? spacing.md : spacing.xs}`,
                  }}
                />
              )}
            </li>
          );
        })}
      </ol>
      {!namesFit && (
        // Already read from the line above, where the step is marked as the current one.
        <div aria-hidden="true" data-current-step-name style={{ ...nameStyle, marginTop: spacing.sm, color: slate[9], overflowWrap: "anywhere" }}>
          {steps[activeIndex]?.label}
        </div>
      )}
    </div>
  );
}

/**
 * § UI/UX Core Principles — "Multi-step forms show a numbered step header.
 * Steps are validated on advance, not at the end." This is the generic
 * step-shell: it owns none of the domain logic or per-step validation —
 * the caller drives activeIndex and decides what onNext does (advance vs.
 * submit), which is what makes the same shell usable for any multi-step
 * flow, not just contact creation.
 */
export function Wizard({
  steps,
  activeIndex,
  children,
  onBack,
  onNext,
  onCancel,
  nextLabel,
  submitLabel,
  backLabel,
  cancelLabel,
  nextDisabled,
  submitting,
  error,
  process,
}: WizardProps) {
  const isLastStep = activeIndex === steps.length - 1;
  // KAN-951: a step that is entered puts the focus on its first field. The
  // «Weiter» the user just pressed becomes the next step's submit in place,
  // so without this the focus sat on «Kontakt erstellen», one Enter away
  // from submitting a form the user had not seen.
  const contentRef = useRef<HTMLDivElement>(null);
  const shownIndex = useRef(activeIndex);
  useEffect(() => {
    if (shownIndex.current === activeIndex) return;
    shownIndex.current = activeIndex;
    contentRef.current?.querySelector<HTMLElement>(FIRST_FIELD)?.focus();
  }, [activeIndex]);

  // KAN-1045: a date the step could not read is not taken along as the value from before.
  const unlessRefused = (act: () => void) => () => {
    if (!focusRefusedEntry(contentRef.current)) act();
  };

  // KAN-1130 (§ Keyboard, ⌘↵ submits a form): on a wizard the form's submit is the step's
  // primary — «Weiter», or the last step's submit — by its own path, never while it is busy.
  const onKeyDown = submitShortcut(onNext, Boolean(submitting || nextDisabled));

  const { stillSubmitting, close, noAnswer } = useHoldWhileSending({ opened: true, submitting: Boolean(submitting), onClose: onCancel });
  const cancelButton = (
    <Button variant="subtle" color="gray" onClick={close} disabled={stillSubmitting} type="button">
      {cancelLabel}
    </Button>
  );

  return (
    // As a process the wizard fills its column, so the bar sits at the window's bottom (ADR-378).
    <div style={{ display: "flex", flexDirection: "column", gap: spacing.xl, ...(process ? { flex: "1 1 auto" } : {}) }} onKeyDown={onKeyDown}>
      {/* KAN-1308: a form of one page has no step line. */}
      {steps.length > 1 && <StepLine steps={steps} activeIndex={activeIndex} />}

      <div ref={contentRef}>{children}</div>

      {error && (
        <div
          style={{
            padding: `${spacing.sm} ${spacing.md}`,
            borderRadius: radius.md,
            backgroundColor: semantic.destructive.surface,
            border: `1px solid ${semantic.destructive.border}`,
            color: semantic.destructive.text,
            fontSize: 14,
          }}
        >
          {error}
        </div>
      )}

      {noAnswer}

      {process ? (
        <StickyActionFooter
          exitAction={cancelButton}
          backAction={activeIndex > 0 && !submitting ? { label: backLabel, onClick: onBack } : undefined}
          nextAction={isLastStep ? undefined : { label: nextLabel, onClick: unlessRefused(onNext) }}
          mainAction={{
            label: submitLabel,
            notReady: process.notReady,
            onClick: unlessRefused(process.onSubmit),
            onNotReady: process.onNotReady,
            loading: submitting,
          }}
        />
      ) : (
        <Group justify="space-between">
          {cancelButton}
          <Group gap="sm">
            {activeIndex > 0 && (
              <Button variant="default" onClick={onBack} type="button" disabled={submitting}>
                {backLabel}
              </Button>
            )}
            <Button onClick={unlessRefused(onNext)} type="button" disabled={nextDisabled} loading={submitting}>
              {isLastStep ? submitLabel : nextLabel}
            </Button>
          </Group>
        </Group>
      )}
    </div>
  );
}
