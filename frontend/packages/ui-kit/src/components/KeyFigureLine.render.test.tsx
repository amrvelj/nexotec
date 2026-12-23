// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { KeyFigureLine } from "./KeyFigureLine";

describe("KeyFigureLine (KAN-1205)", () => {
  it("draws the figures on one line, labelled, separated by «·», named by the caller", () => {
    render(
      <KeyFigureLine
        label="Chiffres clés"
        figures={[
          { label: "Véhicules", value: "30" },
          { label: "Prix", value: "CHF 1'234.00" },
        ]}
      />,
    );
    const line = screen.getByRole("group", { name: "Chiffres clés" });
    expect(line.textContent).toBe("Véhicules 30·Prix CHF 1'234.00");
    expect(screen.getByText("30").tagName).toBe("STRONG");
  });
});
