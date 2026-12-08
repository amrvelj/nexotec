import type { MouseEvent as ReactMouseEvent } from "react";
import { DG_CELL_LINK_CLASS } from "./types";

// KAN-946 — a pinned cell is `position: sticky`, so it paints above the row's
// own link (`.dg-row-link`) and a click on it never reached the link. The row
// (DataGrid.tsx, `Row`) hands such a click to its link here.

/** Elements a click on which is their own, never the row's (KAN-946). */
const OWN_CLICK_TARGETS =
  'a, button, input, select, textarea, label, summary, [role="button"], [role="checkbox"], [role="menuitem"], [role="switch"], [contenteditable="true"], [data-dg-own-click], .' +
  DG_CELL_LINK_CLASS;

/** KAN-946: a click on a row with a link that did not land on the link or on
 * a cell's own control (a pinned cell paints above the link) follows the link. */
export function forwardRowClickToLink(event: ReactMouseEvent<HTMLDivElement>) {
  if (event.defaultPrevented || event.button !== 0) return;
  const target = event.target as Element | null;
  if (!target || target.closest(OWN_CLICK_TARGETS)) return;
  if ((window.getSelection?.()?.toString() ?? "") !== "") return;
  const link = event.currentTarget.querySelector<HTMLAnchorElement>(":scope > a.dg-row-link");
  if (!link) return;
  link.dispatchEvent(
    new MouseEvent("click", {
      bubbles: true,
      cancelable: true,
      button: 0,
      ctrlKey: event.ctrlKey,
      metaKey: event.metaKey,
      shiftKey: event.shiftKey,
      altKey: event.altKey,
    }),
  );
}

