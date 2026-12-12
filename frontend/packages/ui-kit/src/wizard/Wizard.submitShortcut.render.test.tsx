// @vitest-environment jsdom
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import { Wizard } from "./Wizard";
import { testTheme } from "../test/testTheme";

// KAN-1130 (§ Keyboard: ⌘↵ submits a form) — on a wizard ⌘↵ presses the step's primary
// («Weiter», or the last step's submit) by its own path, once, and never while it is busy.

function renderWizard(onNext: () => void, submitting = false) {
  return render(
    <MantineProvider theme={testTheme}>
      <Wizard
        steps={[{ id: "a", label: "Typ" }, { id: "b", label: "Details" }]}
        activeIndex={0}
        onBack={() => {}}
        onNext={onNext}
        onCancel={() => {}}
        nextLabel="Weiter"
        submitLabel="Erstellen"
        backLabel="Zurück"
        cancelLabel="Abbrechen"
        submitting={submitting}
      >
        <input aria-label="Vorname" />
      </Wizard>
    </MantineProvider>,
  );
}

describe("Wizard ⌘↵ (KAN-1130)", () => {
  it("presses the step's primary with ⌘ and with Ctrl, once a press", async () => {
    const user = userEvent.setup();
    const onNext = vi.fn();
    renderWizard(onNext);
    await user.click(screen.getByLabelText("Vorname"));
    await user.keyboard("{Meta>}{Enter}{/Meta}");
    expect(onNext).toHaveBeenCalledTimes(1);
    await user.keyboard("{Control>}{Enter}{/Control}");
    expect(onNext).toHaveBeenCalledTimes(2);
    await user.keyboard("{Enter}");
    expect(onNext).toHaveBeenCalledTimes(2);
  });

  it("does nothing while the step is submitting", async () => {
    const user = userEvent.setup();
    const onNext = vi.fn();
    renderWizard(onNext, true);
    await user.click(screen.getByLabelText("Vorname"));
    await user.keyboard("{Meta>}{Enter}{/Meta}");
    expect(onNext).not.toHaveBeenCalled();
  });
});
