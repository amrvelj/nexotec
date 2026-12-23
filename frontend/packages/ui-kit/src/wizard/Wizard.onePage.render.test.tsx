// @vitest-environment jsdom
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import { Wizard } from "./Wizard";
import { testTheme } from "../test/testTheme";

// KAN-1308: a form of one page keeps the wizard's frame (error slot, footer, ⌘↵) and has no step line.

function wizard(steps: { id: string; label: string }[], onNext = () => {}) {
  return render(
    <MantineProvider theme={testTheme}>
      <Wizard
        steps={steps}
        activeIndex={0}
        onBack={() => {}}
        onNext={onNext}
        onCancel={() => {}}
        nextLabel="Weiter"
        submitLabel="Kontakt erstellen"
        backLabel="Zurück"
        cancelLabel="Abbrechen"
      >
        <input aria-label="Vorname" />
      </Wizard>
    </MantineProvider>,
  );
}

describe("Wizard with one step (KAN-1308)", () => {
  it("draws no step line, and its one button is the submit", async () => {
    const onNext = vi.fn();
    wizard([{ id: "details", label: "Details" }], onNext);
    expect(screen.queryByText("Details")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Weiter" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Zurück" })).not.toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole("button", { name: "Kontakt erstellen" }));
    expect(onNext).toHaveBeenCalledTimes(1);
  });

  it("still draws the step line for a guide of several steps", () => {
    wizard([
      { id: "a", label: "Typ" },
      { id: "b", label: "Details" },
    ]);
    expect(screen.getByText("Typ")).toBeInTheDocument();
    expect(screen.getByText("Details")).toBeInTheDocument();
  });
});
