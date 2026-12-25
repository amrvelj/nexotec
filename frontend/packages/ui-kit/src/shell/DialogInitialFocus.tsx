import { useEffect } from "react";
import { initialFocusTarget } from "./initialFocus";

// Mantine's ModalBase (section > header + body) and the kit's Overlay layer.
const DIALOG = '[role="dialog"][aria-modal="true"]';

// A searchable Select, MultiSelect, Autocomplete or TagsInput: Mantine unfolds its list on focus.
const UNFOLDS_ON_FOCUS = 'input[aria-haspopup="listbox"]:not([readonly])';

/**
 * KAN-946 — a Mantine Modal or Drawer opens on its first field, never on its
 * close button. Mantine's focus trap focuses the content's `[data-autofocus]`
 * element, else its first tabbable one — and the close button in the header
 * comes first, so «Neuer Kontakt» and every dialog without a marked field
 * opened with the focus on «Schliessen», one Enter from closing it.
 *
 * Mounted once by the app (beside its other Mantine defaults), this moves
 * focus that *enters* a dialog on its header — from outside the dialog, as
 * the trap's opening focus does — to the dialog's own first target
 * (`initialFocusTarget`, header left out), which it marks `data-autofocus`
 * as a dialog would by hand. Focus reaching the close button
 * from inside the dialog (Tab, Shift+Tab, a click) stays there, so the
 * button remains reachable by keyboard; a dialog whose body has nothing to
 * focus keeps the close button.
 *
 * KAN-1333 (ADR-NEW-1333) — and it opens with that field's list closed. A
 * searchable Select unfolds its list whenever it is focused, so «Zeit
 * nachtragen» opened with the technicians over the fields below. Mantine 7 has
 * no switch for it, so focus that enters a dialog on such a field, by the
 * trap or by the move above, is kept from the field's own focus handler: the
 * field has the focus, its list opens on a click, on typing, on ↑/↓ and on
 * reaching the field from elsewhere in the dialog, as ever.
 */
export function DialogInitialFocus(): null {
  useEffect(() => {
    // Set while this component itself moves the focus from the header.
    let moving = false;

    const comesFromInside = (event: FocusEvent, dialog: Element) =>
      event.relatedTarget instanceof Node && dialog.contains(event.relatedTarget);

    // Capture on the document: before React's own listener, which sits on the app's root.
    const onFocusInCapture = (event: FocusEvent) => {
      const target = event.target;
      if (!(target instanceof HTMLElement) || !target.matches(UNFOLDS_ON_FOCUS)) return;
      const dialog = target.closest(DIALOG);
      if (dialog && (moving || !comesFromInside(event, dialog))) event.stopPropagation();
    };

    const onFocusIn = (event: FocusEvent) => {
      const target = event.target;
      if (!(target instanceof HTMLElement)) return;
      const header = target.closest("header");
      const dialog = header?.parentElement;
      if (!header || !dialog?.matches(DIALOG)) return;
      if (comesFromInside(event, dialog)) return;
      const first = initialFocusTarget(dialog, header);
      if (!first) return;
      // The trap focuses twice on opening (its ref and its effect, each a
      // timeout); marking the target the way a dialog would by hand makes
      // its second pass land there too, instead of back on the header.
      first.setAttribute("data-autofocus", "");
      moving = true;
      try {
        first.focus({ preventScroll: true });
      } finally {
        moving = false;
      }
    };

    document.addEventListener("focusin", onFocusInCapture, { capture: true });
    document.addEventListener("focusin", onFocusIn);
    return () => {
      document.removeEventListener("focusin", onFocusInCapture, { capture: true });
      document.removeEventListener("focusin", onFocusIn);
    };
  }, []);
  return null;
}
