/**
 * § Keyboard (UI/UX Specification): the global shortcuts the shell answers (KAN-946).
 *
 * | `[` toggle the sidebar | `/` focus the screen's search | `N` the screen's primary action |
 * | `E` edit the focused row / record | `?` the sheet of all shortcuts |
 *
 * `⌘K` is the global search's own (GlobalSearch.tsx); grid keys (`↑ ↓ ↵ Space`) are the grid's.
 *
 * The kit ships no screen, so a screen names its targets with one attribute,
 * `data-shortcut`: `search` on the screen's search box (the grid's `GridToolbar` sets it),
 * `primary` on the screen's one «New …» action (`PrimaryActionButton`). A detail header's filled
 * action is not marked: there it is a business step (confirm a contract, create one), which a
 * single key must not fire unasked (KAN-946 review; the question is Anto's).
 *
 * «Edit» is the row menu's `edit` group (ADR-061: the row menu is the single
 * definition of what can be done to an entity): `E` asks the focused row's row menu, else
 * the record's header overflow, for its action marked `shortcut: "edit"`.
 *
 * «Single-letter shortcuts are suppressed whenever focus is inside a text input.» They are
 * also left alone while a dialog or a menu is open — they would act on the screen behind it —
 * and with a modifier held, which belongs to the browser.
 */

export const SHORTCUT_ATTRIBUTE = "data-shortcut";
export type ShortcutTarget = "search" | "primary";

/** The event a row menu listens for: its enabled action marked `shortcut: "edit"` runs. */
export const EDIT_SHORTCUT_EVENT = "kit-shortcut-edit";
/** Marks a row menu's listener element (RowMenu.tsx). */
export const EDIT_SHORTCUT_ATTRIBUTE = "data-shortcut-edit";
/** Marks a record's header, whose overflow answers `E` when no row has the focus. */
export const RECORD_HEADER_ATTRIBUTE = "data-record-header";

export interface ShortcutHandlers {
  onToggleSidebar: () => void;
  /** Absent: `?` does nothing (the app gave no sheet). */
  onShowSheet?: () => void;
}

function isTyping(target: Element | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  return (
    target.tagName === "INPUT" ||
    target.tagName === "TEXTAREA" ||
    target.tagName === "SELECT" ||
    target.isContentEditable
  );
}

function isShown(element: Element): boolean {
  for (let node: Element | null = element; node; node = node.parentElement) {
    if (
      node instanceof HTMLElement &&
      (node.hidden || node.style.display === "none")
    )
      return false;
    if (node.getAttribute("aria-hidden") === "true") return false;
  }
  return true;
}

function somethingOnTop(target: Element | null): boolean {
  if (document.querySelector('[role="dialog"][aria-modal="true"]')) return true;
  return (
    target instanceof Element &&
    target.closest('[role="menu"], [role="listbox"]') !== null
  );
}

/** The first shown element carrying `data-shortcut="<which>"`. */
export function shortcutTarget(which: ShortcutTarget): HTMLElement | null {
  for (const element of document.querySelectorAll<HTMLElement>(
    `[${SHORTCUT_ATTRIBUTE}="${which}"]`,
  )) {
    if (isShown(element)) return element;
  }
  return null;
}

function editListener(focused: Element | null): Element | null {
  const row =
    focused instanceof Element ? focused.closest('[role="row"]') : null;
  if (row) return row.querySelector(`[${EDIT_SHORTCUT_ATTRIBUTE}]`);
  for (const header of document.querySelectorAll(
    `[${RECORD_HEADER_ATTRIBUTE}]`,
  )) {
    if (!isShown(header)) continue;
    const listener = header.querySelector(`[${EDIT_SHORTCUT_ATTRIBUTE}]`);
    if (listener) return listener;
  }
  return null;
}

/** Answers one keydown; true when it was a shortcut and was acted on. */
export function handleShortcutKey(
  event: KeyboardEvent,
  handlers: ShortcutHandlers,
): boolean {
  if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey)
    return false;
  const target = event.target instanceof Element ? event.target : null;
  if (isTyping(target)) return false;
  if (event.key === "[") {
    handlers.onToggleSidebar();
    return true;
  }
  if (somethingOnTop(target)) return false;
  switch (event.key) {
    case "/": {
      const search = shortcutTarget("search");
      if (!search) return false;
      event.preventDefault(); // the «/» is not typed into the search it focuses
      search.focus();
      return true;
    }
    case "?":
      if (!handlers.onShowSheet) return false;
      event.preventDefault();
      handlers.onShowSheet();
      return true;
    case "n":
    case "N": {
      const primary = shortcutTarget("primary");
      if (
        !primary ||
        primary.matches(":disabled, [aria-disabled='true'], [data-disabled]")
      )
        return false;
      event.preventDefault();
      primary.click();
      return true;
    }
    case "e":
    case "E": {
      const listener = editListener(document.activeElement ?? target);
      if (!listener) return false;
      event.preventDefault();
      listener.dispatchEvent(new CustomEvent(EDIT_SHORTCUT_EVENT));
      return true;
    }
    default:
      return false;
  }
}
