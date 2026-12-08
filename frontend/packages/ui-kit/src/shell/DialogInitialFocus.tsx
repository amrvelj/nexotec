import { useEffect } from "react";
import { initialFocusTarget } from "./initialFocus";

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
 */
export function DialogInitialFocus(): null {
  useEffect(() => {
    const onFocusIn = (event: FocusEvent) => {
      const target = event.target;
      if (!(target instanceof HTMLElement)) return;
      // Mantine's ModalBase: section[role=dialog][aria-modal] > header (title, close) + body.
      const header = target.closest("header");
      const dialog = header?.parentElement;
      if (!header || !dialog?.matches('[role="dialog"][aria-modal="true"]')) return;
      const from = event.relatedTarget;
      if (from instanceof Node && dialog.contains(from)) return;
      const first = initialFocusTarget(dialog, header);
      if (!first) return;
      // The trap focuses twice on opening (its ref and its effect, each a
      // timeout); marking the target the way a dialog would by hand makes
      // its second pass land there too, instead of back on the header.
      first.setAttribute("data-autofocus", "");
      first.focus({ preventScroll: true });
    };
    document.addEventListener("focusin", onFocusIn);
    return () => document.removeEventListener("focusin", onFocusIn);
  }, []);
  return null;
}
