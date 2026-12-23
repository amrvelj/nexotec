import { useId, useState, type ReactElement, type ReactNode } from "react";
import { Button } from "@mantine/core";
import { radius, semantic, shadow, slate, spacing, typography, white, zIndex } from "../tokens";

/** KAN-1293 — the scroll area the bar sticks in may have bottom padding (the shell's `<main>`),
 * and a sticky element stops at that padding's inner edge, not at the window's bottom: the page's
 * content then showed in a strip beneath the bar. A scroll area with such padding names its height
 * in this custom property (`processBarScrollArea`), and the bar sticks that much lower: flush with
 * the area's real bottom edge. Unset — an overlay, the phone shell, a test — it is `bottom: 0`. */
const FOOT = "var(--process-bar-foot, 0px)";

/** What a scroll area with bottom padding puts in its `style`, so a process bar inside it sticks
 * to the area's real bottom edge (KAN-1293): the padding's height in px. */
export function processBarScrollArea(footPx: number): Record<string, string> {
  return { "--process-bar-foot": `${footPx}px` };
}

/** For a scroll area nested inside one that named its foot: custom properties inherit, so a
 * nested area without bottom padding says so (the overlay layer, an overview region). A new scroll
 * area inside the shell's `<main>` that hosts a process bar must spread this, or the bar sits
 * below that area's visible bottom by the shell's foot. */
export const PROCESS_BAR_NO_FOOT: Record<string, string> = processBarScrollArea(0);

/** How pale the main action is until ready: still legible, plainly not the moment yet. */
const PALE = 0.55;

/** A label longer than the bar is wide wraps onto a second line instead of being clipped (Mantine
 * clips a button's label to one line): the bar's own buttons grow in height, never past the bar. */
const WRAPPING_LABEL = {
  root: { height: "auto", minHeight: "var(--button-height)", maxWidth: "100%" },
  inner: { height: "auto" },
  label: { whiteSpace: "normal", overflow: "visible", textAlign: "center", paddingBlock: spacing.xs },
} as const;

/** Words the bar shows: a string or an element (KAN-1208: «not ready» always says why). The type
 * cannot refuse an empty string: a caller builds them from labels that are never empty. */
export type ProcessWords = string | ReactElement;

/** What stands in the way of the main action, in words (KAN-1208's design): grey `words` while
 * not ready (e.g. «Noch offen: Kunde, Fahrzeug»), and once pressed too early `pressedWords` in
 * red as an alert (e.g. «Es fehlt noch: Kunde, Fahrzeug»; omitted, `words` turn red). */
export interface ProcessNotReady {
  words: ProcessWords;
  pressedWords?: ProcessWords;
}

/** ADR-378 (2): the process's one act. Pale until ready, never disabled: pressed too early the
 * bar says what is missing and `onNotReady` takes the user there. */
export interface ProcessMainAction {
  label: ReactNode;
  /** `null` once nothing stands in the way; else what is in the way, in words (no `ready` flag
   * beside them, so «not ready» cannot be written without words). */
  notReady: ProcessNotReady | null;
  /** KAN-1263: what the bar says in grey once nothing stands in the way («Alles da. Einkauf und
   * Verkaufspreis kommen später.»), where the words are while not ready. Most processes say nothing. */
  readyWords?: ProcessWords;
  onClick: () => void;
  /** Called instead of `onClick` while not ready: scroll or focus to what is missing
   * (ADR-378 (2): «goes there» — required, so no process forgets it). */
  onNotReady: () => void;
  loading?: boolean;
}

/** ADR-378 (1): «Weiter», an outline button between the words and the main action — or, in a step
 * with no act of its own, the host's way on (the valuation's «Ohne Konfigurator von Hand erfassen»;
 * Anto, 21.12.2026). */
export interface ProcessNextAction {
  label: ReactNode;
  onClick: () => void;
}

export interface StickyActionFooterProps {
  /** ADR-378 (1): the way out at the left — «Abbrechen» or «Später weitermachen», the caller's
   * own button (it asks its question itself when something was typed). Every process has one, so
   * an element is required: `null` does not compile. */
  exitAction: ReactElement;
  /** A guide of steps (the kit's `Wizard` as a process): «Zurück», subtle, just before «Weiter»
   * (Anto, 21.12.2026, KAN-1208). */
  backAction?: ProcessNextAction;
  nextAction?: ProcessNextAction;
  /** ADR-378: the process's main action, drawn by the bar (the only filled button). A step with
   * no act of its own (finding the car before configuring it) has none. */
  mainAction?: ProcessMainAction;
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
 * KAN-1293 — where the scroll area has bottom padding (the shell's `<main>`),
 * the bar sticks lower by that padding, so while a long process scrolls it is
 * flush with the window's bottom and no content shows beneath it. It never
 * leaves its own column: at the end of the scroll, and on a short page, it
 * sits where it always sat, at the bottom of the page above the free strip.
 *
 * WP-8 PR-2 introduced it as the generation workspace's bottom bar; KAN-305 —
 * it carries its own stacking level (`zIndex.stickyBar`): the content
 * scrolling under it includes positioned controls (NumberInput's spinners in
 * the configurator), which would otherwise paint over the bar.
 */
export function StickyActionFooter({ exitAction, backAction, nextAction, mainAction }: StickyActionFooterProps) {
  const missingId = useId();
  // Pressed too early: the words become an alert, so a screen reader hears them too; each
  // press mounts it anew, so a second early press is announced again.
  const [announced, setAnnounced] = useState(0);
  const notReady = mainAction?.notReady ?? null;
  const shownAsAlert = announced > 0 && notReady !== null;
  const readyWords = notReady === null ? (mainAction?.readyWords ?? null) : null;

  const pressMain = () => {
    if (!mainAction) return;
    if (mainAction.notReady === null) {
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
        bottom: `calc(-1 * ${FOOT})`,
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
      <span style={{ flex: "0 0 auto" }}>{exitAction}</span>
      <span
        key={shownAsAlert ? `alert-${announced}` : "words"}
        id={missingId}
        role={shownAsAlert ? "alert" : undefined}
        style={{
          // With words it claims a line of its own on a narrow window; without, it only fills.
          flex: notReady !== null || readyWords !== null ? "1 1 12rem" : "1 1 0",
          minWidth: 0,
          fontSize: typography.body.size,
          color: shownAsAlert ? semantic.destructive.text : slate[5],
          fontWeight: shownAsAlert ? 600 : undefined,
        }}
      >
        {notReady !== null ? (shownAsAlert ? (notReady.pressedWords ?? notReady.words) : notReady.words) : readyWords}
      </span>
      <span
        data-process-actions=""
        // On a narrow window the buttons wrap onto a second line, still right-aligned, never past the bar.
        style={{ display: "inline-flex", flexWrap: "wrap", justifyContent: "flex-end", alignItems: "center", gap: spacing.sm, marginLeft: "auto", maxWidth: "100%" }}
      >
        {backAction && (
          <Button variant="subtle" onClick={backAction.onClick} styles={WRAPPING_LABEL}>
            {backAction.label}
          </Button>
        )}
        {nextAction && (
          <Button variant="outline" onClick={nextAction.onClick} styles={WRAPPING_LABEL}>
            {nextAction.label}
          </Button>
        )}
        {mainAction && (
          <Button
            variant="filled"
            styles={WRAPPING_LABEL}
            data-ready={notReady === null ? "true" : "false"}
            loading={mainAction.loading}
            onClick={pressMain}
            aria-describedby={notReady !== null ? missingId : undefined}
            // Pale, never disabled (ADR-378 (2)): it still takes the press and the focus.
            style={notReady === null ? undefined : { opacity: PALE }}
          >
            {mainAction.label}
          </Button>
        )}
      </span>
    </div>
  );
}
