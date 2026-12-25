// @vitest-environment jsdom
import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import { Wizard } from "./Wizard";
import { testTheme } from "../test/testTheme";

// KAN-1290 (Anto, 25.12.2026): when the steps' names do not fit on one line, the step line holds the
// circles alone and the current step's name stands under them; with room again it is as before.
// jsdom lays nothing out, so the widths are handed in here: each name 100 px, the line as wide as
// `lineWidth`. Whether that is what a browser draws: apps/dms/e2e-layout/wizardStepLine.layout.ts.

const STEPS = ["Gruppe", "Rechtsträger", "Module", "Erster Manager", "Prüfen"].map((label) => ({ id: label, label }));
// Five names, five circles with their gap, four lines' margins.
const NEEDED = 5 * 100 + 5 * (24 + 8) + 4 * 2 * 14;

let lineWidth = 0;
let observers: (() => void)[] = [];

beforeEach(() => {
  observers = [];
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(callback: () => void) {
        observers.push(callback);
      }
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  );
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
    const width = this.hasAttribute("data-step-line") ? lineWidth : this.hasAttribute("data-step-name") ? 100 : 0;
    return { x: 0, y: 0, top: 0, left: 0, right: width, bottom: 0, width, height: 0, toJSON: () => ({}) };
  });
});

afterEach(() => {
  vi.restoreAllMocks();
});

function wizard(width: number, activeIndex = 1) {
  lineWidth = width;
  return render(
    <MantineProvider theme={testTheme}>
      <Wizard
        steps={STEPS}
        activeIndex={activeIndex}
        onBack={() => {}}
        onNext={() => {}}
        onCancel={() => {}}
        nextLabel="Weiter"
        submitLabel="Betrieb aufnehmen"
        backLabel="Zurück"
        cancelLabel="Neu beginnen"
      >
        <input aria-label="Name" />
      </Wizard>
    </MantineProvider>,
  );
}

const currentName = () => document.querySelector("[data-current-step-name]");
const circles = () => Array.from(document.querySelectorAll<HTMLElement>("[data-step-circle]"));

function resizeTo(width: number) {
  lineWidth = width;
  act(() => observers.forEach((observer) => observer()));
}

describe("Wizard — the step line on a narrow window (KAN-1290)", () => {
  it("draws the circles alone, ✓ on a finished step, and the current step's full name under them", () => {
    wizard(NEEDED - 1);
    expect(currentName()).toHaveTextContent(/^Rechtsträger$/);
    expect(circles().map((circle) => circle.textContent)).toEqual(["", "2", "3", "4", "5"]);
    expect(circles()[0].querySelector("svg")).not.toBeNull();
  });

  it("names every step for assistive technology and marks the current one, in both forms", () => {
    wizard(NEEDED - 1);
    for (const width of [NEEDED - 1, NEEDED]) {
      resizeTo(width);
      const items = within(screen.getByRole("list")).getAllByRole("listitem");
      expect(items.map((item) => item.querySelector("[data-step-name]")?.textContent)).toEqual(STEPS.map((step) => step.label));
      expect(items.map((item) => item.getAttribute("aria-current"))).toEqual([null, "step", null, null, null]);
    }
  });

  it("names a circle's step in a tooltip when the names are not shown, and keeps circles unclickable", async () => {
    const user = userEvent.setup();
    wizard(NEEDED - 1);
    await user.hover(circles()[3]);
    expect(await screen.findByRole("tooltip")).toHaveTextContent("Erster Manager");
    expect(within(screen.getByRole("list")).queryAllByRole("button")).toEqual([]);
    expect(document.querySelectorAll("[data-step-line] [tabindex]")).toHaveLength(0);
  });

  it("shows every name beside its circle when all fit, with no second line and no tooltip", async () => {
    const user = userEvent.setup();
    wizard(NEEDED);
    expect(currentName()).toBeNull();
    for (const step of STEPS) expect(screen.getByText(step.label)).toBeInTheDocument();
    await user.hover(circles()[3]);
    expect(screen.queryByRole("tooltip")).toBeNull();
  });

  it("switches both ways with the width it has", () => {
    wizard(NEEDED);
    resizeTo(NEEDED - 1);
    expect(currentName()).toHaveTextContent("Rechtsträger");
    resizeTo(NEEDED);
    expect(currentName()).toBeNull();
  });
});
