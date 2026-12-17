import type { MouseEvent as ReactMouseEvent } from "react";

// KAN-1178 — a plain cell's text that does not fit ends in «…»; its full text
// shows on hover as the native tooltip (`title`). The row's own link
// (`.dg-row-link`) is positioned over the unpinned cells, so the pointer is on
// the link there, not on the text: the tooltip goes on whatever the pointer is
// on — the link, or a pinned cell's text box, which paints above it — and
// names the text box the pointer is over. Set only while that text is cut, so
// a whole value gets no tooltip.

/** Marks the box holding one line of a plain cell (DataGrid.tsx `CellText`). */
export const CELL_TEXT_ATTRIBUTE = "data-dg-cell-text";
/** Marks a `title` this module set, so it only ever removes its own. */
const OWN_TITLE_ATTRIBUTE = "data-dg-cut-title";

function isCut(box: Element): boolean {
  return box.scrollWidth > box.clientWidth;
}

/** The text box under the pointer: the target's own, or — on the row link —
 * the row's box whose rectangle holds the pointer. */
function textBoxUnderPointer(target: Element, clientX: number, clientY: number): Element | null {
  const own = target.closest(`[${CELL_TEXT_ATTRIBUTE}]`);
  if (own) return own;
  if (!target.classList.contains("dg-row-link")) return null;
  const row = target.parentElement;
  if (!row) return null;
  for (const box of Array.from(row.querySelectorAll(`[${CELL_TEXT_ATTRIBUTE}]`))) {
    const rect = box.getBoundingClientRect();
    if (clientX >= rect.left && clientX < rect.right && clientY >= rect.top && clientY < rect.bottom) return box;
  }
  return null;
}

/** The grid's `onMouseMove`: names a cut cell text on what the pointer is on. */
export function showCutCellText(event: ReactMouseEvent<HTMLElement>) {
  const target = event.target as Element | null;
  if (!target) return;
  const host = target.closest(`[${CELL_TEXT_ATTRIBUTE}]`) ?? (target.classList.contains("dg-row-link") ? target : null);
  if (!host) return;
  const box = textBoxUnderPointer(target, event.clientX, event.clientY);
  const text = box && isCut(box) ? (box.textContent ?? "") : "";
  if (text) {
    if (host.getAttribute("title") !== text) host.setAttribute("title", text);
    host.setAttribute(OWN_TITLE_ATTRIBUTE, "");
  } else if (host.hasAttribute(OWN_TITLE_ATTRIBUTE)) {
    host.removeAttribute("title");
    host.removeAttribute(OWN_TITLE_ATTRIBUTE);
  }
}
