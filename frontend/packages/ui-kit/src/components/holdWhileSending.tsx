import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { Alert, useProps, type ModalProps } from "@mantine/core";
import { AlertTriangle } from "lucide-react";
import { slate } from "../tokens";

/** KAN-1688 (ADR-NEW-1688) — how long a dialog holds while its request has no answer. The server
 * gives a provider thirty seconds at most for a message or a mail, and an ordinary save far less:
 * after that the answer is late or lost. */
export const NO_ANSWER_AFTER_MS = 30_000;

const NoAnswerMessage = createContext<string | null>(null);

/** What a dialog says once it has waited `NO_ANSWER_AFTER_MS`: the caller's words, in the UI language.
 * The app mounts this once, above every dialog; the kit ships no string of its own. */
export function DialogNoAnswerMessage({ message, children }: { message: string; children: ReactNode }) {
  return <NoAnswerMessage.Provider value={message}>{children}</NoAnswerMessage.Provider>;
}

export interface HeldDialog {
  /** The request is on its way and not overdue: neither Escape, ✕, a click beside the dialog nor
   * «Abbrechen» closes it now. */
  stillSubmitting: boolean;
  /** For the dialog's `Modal`: the caller's `onClose`, or nothing while it is held. */
  close: () => void;
  /** For the dialog's `Modal`: the close button, greyed while it is held, with its name kept. */
  closeButtonProps: ModalProps["closeButtonProps"];
  /** Above the dialog's footer: said once it stopped waiting for an answer, else null. */
  noAnswer: ReactNode;
}

/**
 * KAN-1688 (ADR-NEW-1688) — a dialog that is sending is held. Closed then, a refusal landed in a
 * dialog nobody saw any more, so a change that did not happen looked as if it had; and the late
 * answer closed whichever dialog was open by that time.
 *
 * A request nobody answers (the connection went away) must not lock the user in: after
 * `NO_ANSWER_AFTER_MS` the dialog says so and can be closed again. The request itself is left
 * alone, because the server may well have done the work: an answer that still comes closes the dialog
 * or shows the refusal, as ever.
 */
export function useHoldWhileSending({
  opened,
  submitting,
  onClose,
}: {
  opened: boolean;
  submitting: boolean;
  onClose: () => void;
}): HeldDialog {
  const [overdue, setOverdue] = useState(false);
  useEffect(() => {
    if (!submitting) return;
    const timer = setTimeout(() => setOverdue(true), NO_ANSWER_AFTER_MS);
    return () => {
      clearTimeout(timer);
      setOverdue(false);
    };
  }, [submitting]);
  const stillSubmitting = submitting && !overdue;

  // The Escape is the held dialog's, wherever the focus is: the button that was pressed is disabled
  // while it sends, so the browser moves the focus to the page, and an overlay layer under the
  // dialog would take the Escape for its own and close, the dialog with it. A layer leaves an Escape
  // whose default is prevented alone.
  const claimsEscape = opened && stillSubmitting;
  useEffect(() => {
    if (!claimsEscape) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") event.preventDefault();
    };
    window.addEventListener("keydown", onKeyDown, { capture: true });
    return () => window.removeEventListener("keydown", onKeyDown, { capture: true });
  }, [claimsEscape]);

  // The theme names every dialog's close button; props given to the `Modal` replace that name.
  const { closeButtonProps } = useProps<Partial<ModalProps>, Partial<ModalProps>>("Modal", {}, {});
  const message = useContext(NoAnswerMessage);
  return {
    stillSubmitting,
    close: stillSubmitting ? () => {} : onClose,
    closeButtonProps: { ...closeButtonProps, disabled: stillSubmitting },
    noAnswer:
      submitting && overdue && message ? (
        <Alert icon={<AlertTriangle size={16} />} color="yellow" styles={{ root: { borderColor: slate[2] } }}>
          {message}
        </Alert>
      ) : null,
  };
}
