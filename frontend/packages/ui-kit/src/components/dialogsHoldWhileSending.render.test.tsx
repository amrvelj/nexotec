// @vitest-environment jsdom
import { useEffect } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { MantineProvider, MantineThemeProvider, Modal } from "@mantine/core";
import { FormDialog } from "./FormDialog";
import { SendMessageDialog, type SendMessageDialogLabels } from "./SendMessageDialog";
import { DialogNoAnswerMessage, NO_ANSWER_AFTER_MS } from "./holdWhileSending";
import { OverlayProvider, useOverlay } from "../shell/Overlay";
import { testTheme } from "../test/testTheme";

// KAN-1688 (ADR-NEW-1688) — while a dialog's request is on its way it is held by all four ways out:
// Escape, ✕, a click beside it and «Abbrechen». Closed then, a refusal was never seen, and the late
// answer closed whichever dialog was open by that time. When no answer comes, it lets go.

const NO_ANSWER = "Pas encore de réponse";
// Every dialog's close button is named by the app's theme (KAN-946); holding it keeps that name.
const names = { components: { Modal: Modal.extend({ defaultProps: { closeButtonProps: { "aria-label": "Fermer" } } }) } };
const mount = (ui: ReactNode) => (
  <MantineProvider theme={testTheme}>
    <MantineThemeProvider theme={names}>
      <DialogNoAnswerMessage message={NO_ANSWER}>{ui}</DialogNoAnswerMessage>
    </MantineThemeProvider>
  </MantineProvider>
);

const SEND_LABELS: SendMessageDialogLabels = {
  title: "Envoyer", channels: "Canal", text: "Texte", textFixed: "Fixe", noChannel: "Aucun canal",
  chooseChannel: "Choisissez", textMissing: "Texte manquant", send: "Envoyer", cancel: "Annuler", close: "Fermer",
};

interface Shown {
  busy: boolean;
  onClose: () => void;
  opened?: boolean;
}

const DIALOGS: [string, (props: Shown) => ReactNode][] = [
  [
    "FormDialog",
    ({ busy, onClose, opened = true }) => (
      <FormDialog opened={opened} onClose={onClose} title="Modifier" onSubmit={() => {}} submitLabel="Enregistrer" cancelLabel="Annuler" submitting={busy}>
        <input aria-label="Nom" />
      </FormDialog>
    ),
  ],
  [
    "SendMessageDialog",
    ({ busy, onClose, opened = true }) => (
      <SendMessageDialog
        opened={opened}
        onClose={onClose}
        recipientName="Anna"
        channels={[{ channel: "email", label: "E-mail", recipientLine: null, text: "Bonjour", textEditable: true, blockedMessage: null }]}
        preselectedChannel="email"
        onSend={() => {}}
        sending={busy}
        labels={SEND_LABELS}
      />
    ),
  ],
];

const WAYS_OUT: [string, () => void][] = [
  ["Escape", () => void fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" })],
  ["✕", () => void fireEvent.click(screen.getByRole("button", { name: "Fermer" }))],
  ["a click beside it", () => void fireEvent.click(document.querySelector(".mantine-Modal-overlay")!)],
  ["«Abbrechen»", () => void fireEvent.click(screen.getByRole("button", { name: "Annuler" }))],
];

beforeEach(() => void vi.useFakeTimers());
afterEach(() => void vi.useRealTimers());

describe.each(DIALOGS)("%s holds while it sends (KAN-1688)", (_name, dialog) => {
  it.each(WAYS_OUT)("%s closes it at rest, not while it sends, and again once the answer is there", (_way, leave) => {
    const onClose = vi.fn();
    const { rerender } = render(mount(dialog({ busy: false, onClose })));
    leave();
    expect(onClose).toHaveBeenCalledTimes(1);

    rerender(mount(dialog({ busy: true, onClose })));
    leave();
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("button", { name: "Fermer" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Annuler" })).toBeDisabled();

    // A refusal: the dialog stays, and is closed as ever.
    rerender(mount(dialog({ busy: false, onClose })));
    leave();
    expect(onClose).toHaveBeenCalledTimes(2);
  });

  it.each(WAYS_OUT)("no answer for thirty seconds: it says so, and %s closes it", (_way, leave) => {
    const onClose = vi.fn();
    const { rerender } = render(mount(dialog({ busy: true, onClose })));
    act(() => void vi.advanceTimersByTime(NO_ANSWER_AFTER_MS - 1));
    leave();
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.queryByText(NO_ANSWER)).toBeNull();

    act(() => void vi.advanceTimersByTime(1));
    expect(screen.getByRole("alert")).toHaveTextContent(NO_ANSWER);
    leave();
    expect(onClose).toHaveBeenCalledTimes(1);

    // The answer came after all, and the next attempt is held for its own thirty seconds.
    rerender(mount(dialog({ busy: false, onClose })));
    expect(screen.queryByText(NO_ANSWER)).toBeNull();
    rerender(mount(dialog({ busy: true, onClose })));
    act(() => void vi.advanceTimersByTime(NO_ANSWER_AFTER_MS - 1));
    leave();
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("Escape does not close the layer the dialog stands on either, wherever the focus is", () => {
    const onClose = vi.fn();
    function Layer({ busy }: { busy: boolean }) {
      const { push } = useOverlay();
      // eslint-disable-next-line react-hooks/exhaustive-deps
      useEffect(() => push({ key: "layer", content: <p>Couche</p> }), []);
      return dialog({ busy, onClose });
    }
    const tree = (busy: boolean) => mount(<OverlayProvider closeLabel="Fermer la couche"><Layer busy={busy} /></OverlayProvider>);
    render(tree(true));
    // The pressed button is disabled while it sends, so the browser moves the focus to the page.
    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(screen.getByText("Couche")).toBeInTheDocument();
    expect(onClose).not.toHaveBeenCalled();
  });
});
