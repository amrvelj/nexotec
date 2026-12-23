// @vitest-environment jsdom
import { describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import { ProcessParts } from "./ProcessParts";
import { testTheme } from "../test/testTheme";

// ADR-380 (2), KAN-1260: the parts of a process as tiles, each open or done (or one that may be
// left out), in the caller's order; a tile jumps to its part.

describe("ProcessParts (KAN-1260)", () => {
  it("names each part with its state and what was chosen, in the caller's order, and jumps to the part pressed", async () => {
    const onSelect = vi.fn();
    render(
      <MantineProvider theme={testTheme}>
        <ProcessParts
          label="Teile der Offerte"
          parts={[
            { id: "contact", label: "Kontakt", state: "done", stateLabel: "erledigt", detail: "Laura Meier", onSelect: () => onSelect("contact") },
            { id: "vehicle", label: "Fahrzeug", state: "open", stateLabel: "offen", onSelect: () => onSelect("vehicle") },
            { id: "trade_in", label: "Eintauschfahrzeug", state: "optional", stateLabel: "freiwillig", detail: "Freiwillig", onSelect: () => onSelect("trade_in") },
          ]}
        />
      </MantineProvider>,
    );
    const row = screen.getByRole("navigation", { name: "Teile der Offerte" });
    const tiles = within(row).getAllByRole("button");
    // What is drawn: the name, and under it the chosen value or the word about an open part.
    expect(tiles.map((tile) => tile.textContent)).toEqual(["KontaktLaura Meier", "Fahrzeug", "EintauschfahrzeugFreiwillig"]);
    expect(tiles.map((tile) => tile.getAttribute("data-part-state"))).toEqual(["done", "open", "optional"]);
    // Only a done part carries the tick.
    expect(tiles.map((tile) => tile.querySelector("svg") !== null)).toEqual([true, false, false]);
    // What a screen reader hears: the name, the value of a done part, the state in words.
    expect(tiles.map((tile) => tile.getAttribute("aria-label"))).toEqual([
      "Kontakt: Laura Meier, erledigt",
      "Fahrzeug: offen",
      "Eintauschfahrzeug: freiwillig",
    ]);
    await userEvent.setup().click(tiles[1]);
    expect(onSelect).toHaveBeenCalledExactlyOnceWith("vehicle");
  });
});
