// @vitest-environment jsdom
import { useState } from "react";
import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import { Wizard } from "./Wizard";
import { testTheme } from "../test/testTheme";

// KAN-951 — «Weiter» becomes the last step's submit in place, so the focus
// stayed on «Kontakt erstellen» when step 2 opened, one Enter from a submit
// of a form the user had not seen. A step that is entered focuses its first field.

function TwoSteps() {
  const [step, setStep] = useState(0);
  return (
    <MantineProvider theme={testTheme}>
      <Wizard
        steps={[
          { id: "a", label: "Typ" },
          { id: "b", label: "Details" },
        ]}
        activeIndex={step}
        onBack={() => setStep(0)}
        onNext={() => setStep(1)}
        onCancel={() => {}}
        nextLabel="Weiter"
        submitLabel="Erstellen"
        backLabel="Zurück"
        cancelLabel="Abbrechen"
      >
        {step === 0 ? (
          <button type="button">Privatperson</button>
        ) : (
          <>
            <input type="hidden" name="secret" />
            <input aria-label="Vorname" />
            <input aria-label="Nachname" />
          </>
        )}
      </Wizard>
    </MantineProvider>
  );
}

describe("Wizard — a step opens on its first field (KAN-951)", () => {
  it("focuses the next step's first field, not the button that now submits", async () => {
    const user = userEvent.setup();
    render(<TwoSteps />);
    await user.click(screen.getByRole("button", { name: "Weiter" }));

    expect(screen.getByRole("textbox", { name: "Vorname" })).toHaveFocus();
    expect(screen.getByRole("button", { name: "Erstellen" })).not.toHaveFocus();
  });

  it("focuses the first choice when going back, and nothing on the first render", async () => {
    const user = userEvent.setup();
    render(<TwoSteps />);
    expect(document.body).toHaveFocus();
    await user.click(screen.getByRole("button", { name: "Weiter" }));
    await user.click(screen.getByRole("button", { name: "Zurück" }));

    expect(screen.getByRole("button", { name: "Privatperson" })).toHaveFocus();
  });
});
