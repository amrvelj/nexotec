import { flushSync } from "react-dom";

/**
 * KAN-1045 — a typed date or time the kit could not read («31.02.2026», «8:5»). The field keeps the
 * text and says so; the caller still holds the last value it was given. A form that submitted now
 * would send that one (or an empty one) as if the user had meant it. And a figure outside its number
 * field's bounds (KAN-1714), which the caller holds as typed.
 *
 * Whether `root` holds a refused entry; if so, focuses the first one, whose message is on screen,
 * and unfolds the `FoldableSection` it was folded away in. The kit's `FormDialog`, `Wizard` and
 * `submitShortcut` ask it before they submit. A form with a footer of its own asks it first in its
 * submit: `if (focusRefusedEntry(formRef.current)) return`.
 */
export function focusRefusedEntry(root: ParentNode | null | undefined): boolean {
  const refused = root?.querySelector<HTMLElement>("[data-refused-entry]:not(:disabled)");
  if (!refused) return false;
  const folded = refused.closest<HTMLElement>("[hidden]");
  const unfold = folded && document.querySelector<HTMLElement>(`[aria-controls="${folded.id}"][aria-expanded="false"]`);
  if (unfold) flushSync(() => unfold.click());
  refused.focus();
  // The browser's own word to a field a submit is refused for. A number field still focused — a tap on a
  // phone's button leaves the focus where it is — says its sentence on it (KAN-1714).
  refused.dispatchEvent(new Event("invalid", { cancelable: true }));
  return true;
}

/**
 * Whether `root` holds a date or time field whose text the caller does not have: half typed, refused,
 * or not handed on yet. What asks before it throws typed entries away counts it as typed.
 */
export function hasOpenEntry(root: ParentNode | null | undefined): boolean {
  return Boolean(root?.querySelector("[data-open-entry]"));
}
