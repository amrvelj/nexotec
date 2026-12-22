// The fields a user types or picks in.
const FIELDS = [
  'input:not([type="hidden"]):not([disabled])',
  "select:not([disabled])",
  "textarea:not([disabled])",
  '[contenteditable="true"]',
].join(", ");

// Every element a keyboard reaches by Tab.
const TABBABLE = [
  FIELDS,
  "button:not([disabled])",
  "a[href]",
  '[tabindex]:not([tabindex="-1"])',
].join(", ");

function shown(element: HTMLElement, container: ParentNode): boolean {
  for (let node: HTMLElement | null = element; node && node !== container; node = node.parentElement) {
    if (node.hidden || node.getAttribute("aria-hidden") === "true" || node.hasAttribute("inert")) return false;
    const style = node.ownerDocument.defaultView?.getComputedStyle(node);
    if (style && (style.display === "none" || style.visibility === "hidden")) return false;
  }
  return true;
}

/**
 * KAN-946 — where a dialog or an overlay layer puts the focus
 * when it opens: the element its content marks `data-autofocus` (Mantine's
 * own convention, which its Modal's focus trap honours), else its first
 * field — not a field hint's icon beside its label — else its first
 * tabbable element: a choice such as the contact type's choice, or a
 * confirmation's first button.
 * `skip` leaves out the chrome around the content (a dialog's header with
 * its close button): the close button is never where a dialog starts, but
 * stays one Shift+Tab away.
 */
export function initialFocusTarget(container: ParentNode, skip?: Element | null): HTMLElement | null {
  const marked = container.querySelector<HTMLElement>("[data-autofocus]");
  if (marked && !skip?.contains(marked)) return marked;
  return first(container, FIELDS, skip) ?? first(container, TABBABLE, skip);
}

function first(container: ParentNode, selector: string, skip?: Element | null): HTMLElement | null {
  for (const element of Array.from(container.querySelectorAll<HTMLElement>(selector))) {
    if (skip?.contains(element) || element.tabIndex < 0) continue;
    if (shown(element, container)) return element;
  }
  return null;
}
