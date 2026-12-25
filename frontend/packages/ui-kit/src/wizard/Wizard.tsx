import { useEffect, useRef, type ReactNode } from "react";
import { Check } from "lucide-react";
import { Button, Group } from "@mantine/core";
import { purple, radius, semantic, slate, spacing, typography, white } from "../tokens";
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

  return (
    // As a process the wizard fills its column, so the bar sits at the window's bottom (ADR-378).
    <div style={{ display: "flex", flexDirection: "column", gap: spacing.xl, ...(process ? { flex: "1 1 auto" } : {}) }} onKeyDown={onKeyDown}>
      {/* KAN-1308: a form of one page has no step line. */}
      {steps.length > 1 && <div style={{ display: "flex", alignItems: "center" }}>
        {steps.map((step, index) => {
          const isCompleted = index < activeIndex;
          const isActive = index === activeIndex;
          const circleColor = isCompleted || isActive ? purple[6] : "transparent";
          const circleBorder = isCompleted || isActive ? purple[6] : slate[3];
          const textColor = isCompleted || isActive ? slate[9] : slate[4];

          return (
            <div key={step.id} style={{ display: "flex", alignItems: "center", flex: index < steps.length - 1 ? 1 : undefined }}>
              <div style={{ display: "flex", alignItems: "center", gap: spacing.sm, flexShrink: 0 }}>
                <div
                  aria-hidden="true"
                  style={{
                    width: 24,
                    height: 24,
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
                <span style={{ fontSize: typography.bodyStrong.size, fontWeight: typography.bodyStrong.weight, color: textColor, whiteSpace: "nowrap" }}>
                  {step.label}
                </span>
              </div>
              {index < steps.length - 1 && (
                <div
                  aria-hidden="true"
                  style={{ flex: 1, height: 1.5, backgroundColor: isCompleted ? purple[6] : slate[2], margin: `0 ${spacing.md}` }}
                />
              )}
            </div>
          );
        })}
      </div>}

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

      {process ? (
        <StickyActionFooter
          exitAction={
            <Button variant="subtle" color="gray" onClick={onCancel} type="button">
              {cancelLabel}
            </Button>
          }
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
          <Button variant="subtle" color="gray" onClick={onCancel} type="button">
            {cancelLabel}
          </Button>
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
