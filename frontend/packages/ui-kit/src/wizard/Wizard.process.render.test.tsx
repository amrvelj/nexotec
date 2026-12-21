// @vitest-environment jsdom
import { describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import { Wizard, type WizardProps } from "./Wizard";
import { testTheme } from "../test/testTheme";

// KAN-1208 (UIR-05 PR 5; ADR-378; Anto, 21.12.2026) — a wizard that is a process on a page draws
// its actions in the kit's process bar; in a dialog (no `process`) it keeps its own footer.

const STEPS = [
  { id: "a", label: "Eins" },
  { id: "b", label: "Zwei" },
];

function wizard(over: Partial<WizardProps> = {}) {
  return (
    <MantineProvider theme={testTheme}>
      <Wizard
        steps={STEPS}
        activeIndex={0}
        onBack={() => {}}
        onNext={() => {}}
        onCancel={() => {}}
        nextLabel="Weiter"
        submitLabel="Anlegen"
        backLabel="Zurück"
        cancelLabel="Neu beginnen"
        {...over}
      >
        <input aria-label="Feld" />
      </Wizard>
    </MantineProvider>
  );
}

const barButtons = (bar: HTMLElement) => Array.from(bar.querySelectorAll("button")).map((b) => b.textContent);

describe("Wizard — as a process (KAN-1208)", () => {
  it("draws the bar: way out, «Weiter», and the main act on the first step, pale while not ready", async () => {
    const onSubmit = vi.fn();
    const onNotReady = vi.fn();
    const { container } = render(wizard({ process: { notReady: { words: "Noch offen: Zwei" }, onSubmit, onNotReady } }));
    const bar = container.querySelector("[data-process-bar]") as HTMLElement;

    expect(barButtons(bar)).toEqual(["Neu beginnen", "Weiter", "Anlegen"]);
    expect(bar).toHaveTextContent("Noch offen: Zwei");
    await userEvent.click(within(bar).getByRole("button", { name: "Anlegen" }));
    expect(onNotReady).toHaveBeenCalledTimes(1);
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it("on the last step has «Zurück» and no «Weiter»; ready, the main act submits", async () => {
    const onSubmit = vi.fn();
    const { container } = render(wizard({ activeIndex: 1, process: { notReady: null, onSubmit, onNotReady: () => {} } }));
    const bar = container.querySelector("[data-process-bar]") as HTMLElement;

    expect(barButtons(bar)).toEqual(["Neu beginnen", "Zurück", "Anlegen"]);
    await userEvent.click(within(bar).getByRole("button", { name: "Anlegen" }));
    expect(onSubmit).toHaveBeenCalledTimes(1);
  });

  it("without `process` keeps its dialog footer and draws no bar", () => {
    const { container } = render(wizard());
    expect(container.querySelector("[data-process-bar]")).toBeNull();
    expect(screen.getByRole("button", { name: "Weiter" })).toBeInTheDocument();
  });
});
