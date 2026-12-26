// @vitest-environment jsdom
import type React from "react";
import { describe, expect, it } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider, TextInput } from "@mantine/core";
import { FoldableSection } from "./FoldableSection";
import { FieldGrid, FIELD_GRID_MIN_COLUMN_WIDTH } from "./FieldGrid";
import { testTheme } from "../test/testTheme";

// KAN-923 (Anto, 2026-12-08, option 1): the spec sheet's named sections fold
// away, and their fields sit in a grid where each keeps at least ~200 px.

function section() {
  return render(
    <MantineProvider theme={testTheme}>
      <FoldableSection title="Motor & Antrieb" sectionId="powertrain">
        <FieldGrid>
          <TextInput label="Hubraum" />
        </FieldGrid>
      </FoldableSection>
    </MantineProvider>,
  );
}

describe("FoldableSection (KAN-923)", () => {
  it("is open at first, names its fold button with the title, and folds and unfolds", async () => {
    const user = userEvent.setup();
    const { container } = section();
    const toggle = screen.getByRole("button", { name: "Motor & Antrieb" });
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("textbox", { name: "Hubraum" })).toBeVisible();
    expect(container.querySelector('[data-section="powertrain"]')).not.toBeNull();

    await user.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    // Folded: hidden, never unmounted — what a field holds survives.
    expect(screen.queryByRole("textbox", { name: "Hubraum" })).not.toBeInTheDocument();
    expect(container.querySelector("input")).not.toBeNull();

    await user.click(toggle);
    expect(screen.getByRole("textbox", { name: "Hubraum" })).toBeVisible();
  });
});

describe("FieldGrid (KAN-923)", () => {
  it("fits as many columns as keep each field at least ~200 px wide", () => {
    const { container } = section();
    const grid = container.querySelector("[data-field-grid]") as HTMLElement;
    expect(FIELD_GRID_MIN_COLUMN_WIDTH).toBe(200);
    expect(grid.style.gridTemplateColumns).toBe("repeat(auto-fill, minmax(200px, 1fr))");
  });
});

// KAN-1308: a caller that holds the fold can open it itself (a refused save naming a field inside).
describe("FoldableSection held by its caller (KAN-1308)", () => {
  it("follows `open`, and reports a press through `onOpenChange`", async () => {
    const user = userEvent.setup();
    const changes: boolean[] = [];
    const view = (open: boolean) => (
      <MantineProvider theme={testTheme}>
        <FoldableSection title="Weitere Angaben" open={open} onOpenChange={(next) => changes.push(next)}>
          <TextInput label="IBAN" />
        </FoldableSection>
      </MantineProvider>
    );
    const { rerender } = render(view(false));
    const toggle = screen.getByRole("button", { name: "Weitere Angaben" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("textbox", { name: "IBAN" })).not.toBeInTheDocument();

    await user.click(toggle);
    expect(changes).toEqual([true]);
    // The caller decides: until it passes `open`, the section stays as it was.
    expect(toggle).toHaveAttribute("aria-expanded", "false");

    rerender(view(true));
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("textbox", { name: "IBAN" })).toBeVisible();
  });
});

// KAN-1266 (ADR-380 (9)): the sections of a record that is one page instead of tabs.
describe("FoldableSection as a section of a one-page record (KAN-1266)", () => {
  const view = (props: Partial<React.ComponentProps<typeof FoldableSection>>) => (
    <MantineProvider theme={testTheme}>
      <FoldableSection title="Planung" scope="page" sectionId="planning" state="2 Termine gebucht" {...props}>
        <p>Lift 1</p>
      </FoldableSection>
    </MantineProvider>
  );

  it("folded, it says where it stands in one line beside its title; open, it shows what it holds instead", async () => {
    const user = userEvent.setup();
    render(view({ defaultOpen: false }));
    const region = screen.getByRole("region", { name: "Planung" });
    // The fold button is named by the title alone, the state stands beside it.
    const toggle = within(region).getByRole("button", { name: "Planung" });
    expect(within(region).getByText("2 Termine gebucht")).toBeVisible();
    expect(within(region).getByText("Lift 1")).not.toBeVisible();

    await user.click(toggle);
    expect(within(region).getByText("Lift 1")).toBeVisible();
    expect(within(region).queryByText("2 Termine gebucht")).toBeNull();
  });

  it("always open: a titled region without a fold button, whatever the caller's fold says", () => {
    render(view({ alwaysOpen: true, open: false }));
    const region = screen.getByRole("region", { name: "Planung" });
    expect(within(region).queryByRole("button")).toBeNull();
    expect(within(region).getByText("Lift 1")).toBeVisible();
    expect(within(region).queryByText("2 Termine gebucht")).toBeNull();
  });

  it("a section of a form stays what it was: no region of its own", () => {
    render(view({ scope: "form" }));
    expect(screen.queryByRole("region")).toBeNull();
  });
});
