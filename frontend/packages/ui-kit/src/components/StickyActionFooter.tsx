import { useId, useState, type ReactNode } from "react";
import { Button, Tooltip } from "@mantine/core";
import { radius, semantic, shadow, slate, spacing, typography, white, zIndex } from "../tokens";

/** ADR-378 (2): the process's one act. Pale until `ready`, never disabled:
 * pressed too early the bar says what is missing (its `missingLabelPressed`,
 * else its `missingLabel`, in red as an alert) and `onNotReady` takes the user there. */
/** How pale the main action is until ready: still legible, plainly not the moment yet. */
const PALE = 0.55;

export interface ProcessMainAction {
  label: ReactNode;
  ready: boolean;
  onClick: () => void;
  /** Called instead of `onClick` while not ready: scroll or focus to what is missing
   * (ADR-378 (2): «goes there» — required, so no process forgets it). */
  onNotReady: () => void;
  loading?: boolean;
}

/** ADR-378 (1): «Weiter», an outline button between the words and the main action. */
export interface ProcessNextAction {
  label: ReactNode;
  onClick: () => void;
}

export interface StickyActionFooterProps {
  /** ADR-378 (1): the way out at the left — «Abbrechen» or «Später weitermachen», the caller's
   * own button (it asks its question itself when something was typed). */
  exitAction?: ReactNode;
  /** e.g. "Noch offen: Kunde, Fahrzeug" — what is still missing, in words, grey. Omit (or pass
   * null) once nothing is missing. */
  missingLabel?: ReactNode;
  /** With `mainAction`: the words once the main action was pressed too early, e.g. "Es fehlt
   * noch: Kunde, Fahrzeug" — shown in red as an alert (KAN-1208's design: grey «Noch offen» while
   * not ready, red «Es fehlt noch» after an early press). Omitted, `missingLabel` turns red. */
  missingLabelPressed?: ReactNode;
  nextAction?: ProcessNextAction;
  /** ADR-378: the process's main action, drawn by the bar (the only filled button). */
  mainAction?: ProcessMainAction;
  /** Before ADR-378: the caller's own button at the right. Kept for the pages UIR-05's later
   * pull requests move onto `mainAction`, one module each; not for a new process. */
  primaryAction?: ReactNode;
  /** KAN-368 (ADR-061: a disabled action says why) — with `primaryAction` only: the reason the
   * caller's action is disabled when `missingLabel` does not name it, shown on hover; `null`
   * while there is none. A `mainAction` is never disabled, so it needs none. */
  primaryDisabledReason?: string | null;
}

/**
 * The process bar (ADR-378; UI/UX Specification, «Processes: where the main
 * action sits»; KAN-1208, UIR-05 PR 1). In a process — a guide of several
 * parts that ends in one act — the actions sit in this one bar at the bottom,
 * always in this order: the way out at the left, then in words what is still
 * missing, then «Weiter» as an outline button, and at the far right the main
 * action, the only filled button on the screen. The bar ships no string of its
 * own: every label is the caller's.
 *
 * At the bottom of the window: the bar is sticky at the bottom of the page's
 * scroll area, so it stays in view while a long guide scrolls under it and
 * never covers the side navigation (a `position: fixed` bar would), and it
 * takes the free height above it (`margin-top: auto`), so on a short page it
 * still sits at the bottom of the window — the process page lays its parts
 * out as a column that fills the window, as each page UIR-05 moves onto the
 * bar does. On a narrow window the words wrap onto their own line above the
 * buttons.
 *
 * WP-8 PR-2 introduced it as the generation workspace's bottom bar; KAN-305 —
 * it carries its own stacking level (`zIndex.stickyBar`): the content
 * scrolling under it includes positioned controls (NumberInput's spinners in
 * the configurator), which would otherwise paint over the bar.
 */
export function StickyActionFooter({
  exitAction,
  missingLabel,
  missingLabelPressed,
  nextAction,
  mainAction,
  primaryAction,
  primaryDisabledReason,
}: StickyActionFooterProps) {
  const missingId = useId();
  // Pressed too early: the words become an alert, so a screen reader hears them too; each
  // press mounts it anew, so a second early press is announced again.
  const [announced, setAnnounced] = useState(0);
  const hasMissing = missingLabel !== undefined && missingLabel !== null && missingLabel !== false;
  const shownAsAlert = announced > 0 && hasMissing && mainAction !== undefined && !mainAction.ready;

  const pressMain = () => {
    if (!mainAction) return;
    if (mainAction.ready) {
      setAnnounced(0);
      mainAction.onClick();
      return;
    }
    setAnnounced((count) => count + 1);
    mainAction.onNotReady();
  };

  return (
    <div
      data-process-bar=""
      style={{
        position: "sticky",
        bottom: 0,
        marginTop: "auto",
        zIndex: zIndex.stickyBar,
        display: "flex",
        flexWrap: "wrap",
        alignItems: "center",
        gap: spacing.md,
        padding: `${spacing.md} ${spacing.lg}`,
        borderRadius: radius.lg,
        border: `1px solid ${slate[2]}`,
        backgroundColor: white,
        boxShadow: shadow.md,
      }}
    >
      {exitAction !== undefined && <span style={{ flex: "0 0 auto" }}>{exitAction}</span>}
      <span
        key={shownAsAlert ? `alert-${announced}` : "words"}
        id={missingId}
        role={shownAsAlert ? "alert" : undefined}
        style={{
          // With words it claims a line of its own on a narrow window; without, it only fills.
          flex: hasMissing ? "1 1 12rem" : "1 1 0",
          minWidth: 0,
          fontSize: typography.body.size,
          color: shownAsAlert ? semantic.destructive.text : slate[5],
          fontWeight: shownAsAlert ? 600 : undefined,
        }}
      >
        {shownAsAlert && missingLabelPressed !== undefined && missingLabelPressed !== null ? missingLabelPressed : missingLabel}
      </span>
      <span data-process-actions="" style={{ display: "inline-flex", alignItems: "center", gap: spacing.sm, marginLeft: "auto" }}>
        {nextAction && (
          <Button variant="outline" onClick={nextAction.onClick}>
            {nextAction.label}
          </Button>
        )}
        {mainAction && (
          <Button
            variant="filled"
            data-ready={mainAction.ready ? "true" : "false"}
            loading={mainAction.loading}
            onClick={pressMain}
            aria-describedby={hasMissing && !mainAction.ready ? missingId : undefined}
            // Pale, never disabled (ADR-378 (2)): it still takes the press and the focus.
            style={mainAction.ready ? undefined : { opacity: PALE }}
          >
            {mainAction.label}
          </Button>
        )}
        {primaryAction !== undefined &&
          (primaryDisabledReason === undefined ? (
            primaryAction
          ) : (
            // A disabled button fires no pointer events, so the tooltip anchors
            // on a wrapper that does (as in DetailHeader). The wrapper stays while
            // the reason comes and goes, so the action is never re-mounted.
            <Tooltip label={primaryDisabledReason} disabled={!primaryDisabledReason}>
              <span style={{ display: "inline-block" }}>{primaryAction}</span>
            </Tooltip>
          ))}
      </span>
    </div>
  );
}
