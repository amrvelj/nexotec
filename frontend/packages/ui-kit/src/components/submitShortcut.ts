import type { KeyboardEvent } from "react";
import { focusRefusedEntry } from "./refusedEntry";

/**
 * § Keyboard: ⌘↵ / Ctrl+↵ anywhere in a form dialog submits it (KAN-1101, KAN-1130).
 *
 * The one place the key is read: the kit's `FormDialog` and `Wizard` (⌘↵ presses the
 * step's primary, «Weiter» or the last step's submit) use it, and a dialog that keeps
 * its own footer on a bare Mantine `Modal` puts it on the dialog's content as
 * `onKeyDown={submitShortcut(submit, inFlight)}`. `submit` is the submit button's own
 * path (one key press, one submission). While `inFlight` the key does nothing, as
 * the button does nothing while it shows its loader (ui-forms.md: a submit is
 * blocked only while its request runs). A plain Enter stays the field's. A date or time
 * that could not be read takes the focus instead (KAN-1045, `focusRefusedEntry`).
 * `src/architecture/form-dialogs-answer-the-submit-key.test.ts` (app) refuses a form
 * in a bare `Modal` without it, in the app and in the kit.
 */
export function submitShortcut(submit: () => unknown, inFlight = false) {
  return (event: KeyboardEvent<HTMLElement>) => {
    if (event.key !== "Enter" || !(event.metaKey || event.ctrlKey) || event.defaultPrevented) return;
    event.preventDefault();
    // A held key repeats: one press is one submission.
    if (inFlight || event.repeat || focusRefusedEntry(event.currentTarget)) return;
    void submit();
  };
}
