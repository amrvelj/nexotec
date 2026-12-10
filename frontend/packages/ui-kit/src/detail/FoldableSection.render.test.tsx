// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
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
