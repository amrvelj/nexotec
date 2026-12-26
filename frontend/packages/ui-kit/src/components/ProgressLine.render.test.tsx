// @vitest-environment jsdom
import type React from "react";
import { describe, expect, it } from "vitest";
import { render, screen, within } from "@testing-library/react";
import { MantineProvider } from "@mantine/core";
import { ProgressLine, type ProgressStep } from "./ProgressLine";
import { testTheme } from "../test/testTheme";

// KAN-1266 (ADR-380 (9)): the line of steps a record goes through — reached, current, still open.

const STEPS: ProgressStep[] = [
  { id: "promised", label: "Zugesagt", state: "done", stateLabel: "erreicht" },
  { id: "planned", label: "Eingeplant", state: "current", stateLabel: "jetzt" },
  { id: "arrived", label: "Fahrzeug ist da", state: "done", stateLabel: "erreicht" },
  { id: "work", label: "In Arbeit", state: "open", stateLabel: "offen" },
];

function line(props: Partial<React.ComponentProps<typeof ProgressLine>> = {}) {
  render(
    <MantineProvider theme={testTheme}>
      <ProgressLine label="Stand des Auftrags" steps={STEPS} {...props} />
    </MantineProvider>,
  );
  return screen.getByRole("list", { name: "Stand des Auftrags" });
}

describe("ProgressLine (KAN-1266)", () => {
  it("draws every step in order: a tick on a reached one, its number on one that is not", () => {
    const steps = within(line()).getAllByRole("listitem");
    expect(steps.map((step) => step.getAttribute("data-step"))).toEqual(["promised", "planned", "arrived", "work"]);
    expect(steps.map((step) => step.getAttribute("data-step-state"))).toEqual(["done", "current", "done", "open"]);
    // Each step tells its own truth: the third is reached though the second is not.
    expect(steps.map((step) => step.querySelector("svg") !== null)).toEqual([true, false, true, false]);
    expect(steps.map((step) => step.querySelector("[data-step-dot]")?.textContent)).toEqual(["", "2", "", "4"]);
  });

  it("names the current step to a screen reader, and each step's state in words", () => {
    const steps = within(line()).getAllByRole("listitem");
    expect(steps.map((step) => step.getAttribute("aria-current"))).toEqual([null, "step", null, null]);
    expect(steps.map((step) => step.textContent)).toEqual(["Zugesagterreicht", "2Eingeplantjetzt", "Fahrzeug ist daerreicht", "4In Arbeitoffen"]);
  });

  it("muted, it is grey and carries the badge of the state that ended it", () => {
    line({ muted: true, badge: <span>Storniert</span>, steps: STEPS.map((step) => (step.state === "current" ? { ...step, state: "open" } : step)) });
    expect(screen.getByText("Storniert")).toBeVisible();
    const wrapper = screen.getByRole("list", { name: "Stand des Auftrags" }).parentElement;
    expect(wrapper).toHaveAttribute("data-muted", "true");
  });
});
