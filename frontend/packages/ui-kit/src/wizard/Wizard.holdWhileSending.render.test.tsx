// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { MantineProvider } from "@mantine/core";
import { DialogNoAnswerMessage, NO_ANSWER_AFTER_MS } from "../components/holdWhileSending";
import { testTheme } from "../test/testTheme";
import { Wizard, type WizardProps } from "./Wizard";

// KAN-1700 (ADR-466) — the wizard's «Abbrechen» waits while the wizard sends, as every dialog's does:
// left in that moment, a refusal is never seen. When no answer comes, it lets go and says so.

const NO_ANSWER = "Pas encore de réponse";
const FORMS: [string, Partial<WizardProps>][] = [
  ["in a dialog", {}],
  ["as a process on a page", { process: { notReady: null, onSubmit: () => {}, onNotReady: () => {} } }],
];

const wizard = (over: Partial<WizardProps>) => (
  <MantineProvider theme={testTheme}>
    <DialogNoAnswerMessage message={NO_ANSWER}>
      <Wizard
        steps={[{ id: "a", label: "Eins" }]}
        activeIndex={0}
        onBack={() => {}}
        onNext={() => {}}
        onCancel={() => {}}
        nextLabel="Weiter"
        submitLabel="Anlegen"
        backLabel="Zurück"
        cancelLabel="Abbrechen"
        {...over}
      >
        <input aria-label="Feld" />
      </Wizard>
    </DialogNoAnswerMessage>
  </MantineProvider>
);

const cancel = () => screen.getByRole("button", { name: "Abbrechen" });

beforeEach(() => void vi.useFakeTimers());
afterEach(() => void vi.useRealTimers());

describe.each(FORMS)("the wizard %s holds its «Abbrechen» while it sends (KAN-1700)", (_form, over) => {
  it("leaves at rest, not while it sends, and again once it was refused", () => {
    const onCancel = vi.fn();
    const { rerender } = render(wizard({ ...over, onCancel }));
    fireEvent.click(cancel());
    expect(onCancel).toHaveBeenCalledTimes(1);

    rerender(wizard({ ...over, onCancel, submitting: true }));
    expect(cancel()).toBeDisabled();
    fireEvent.click(cancel());
    expect(onCancel).toHaveBeenCalledTimes(1);

    rerender(wizard({ ...over, onCancel, error: "Abgelehnt" }));
    fireEvent.click(cancel());
    expect(onCancel).toHaveBeenCalledTimes(2);
  });

  it("no answer for thirty seconds: it says so, and «Abbrechen» leaves", () => {
    const onCancel = vi.fn();
    render(wizard({ ...over, onCancel, submitting: true }));
    act(() => void vi.advanceTimersByTime(NO_ANSWER_AFTER_MS - 1));
    fireEvent.click(cancel());
    expect(onCancel).not.toHaveBeenCalled();
    expect(screen.queryByText(NO_ANSWER)).toBeNull();

    act(() => void vi.advanceTimersByTime(1));
    expect(screen.getByText(NO_ANSWER)).toBeInTheDocument();
    fireEvent.click(cancel());
    expect(onCancel).toHaveBeenCalledTimes(1);
  });
});
