// @vitest-environment jsdom
import { useState } from "react";
import { MantineProvider } from "@mantine/core";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { FR_GRID_TOOLBAR_LABELS } from "../test/frenchLabels";
import { testTheme } from "../test/testTheme";
import { ColumnChooser } from "./ColumnChooser";
import { defaultColumnLayout, type ColumnLayoutState, type ColumnRegistryEntry } from "./columnLayout";

// KAN-946 (FR-UI-02, «Group presets»): the chooser offers «Alle», «Keine» and «Standard» on every list. The
// presets were a prop no list passed, so a grid of forty columns was emptied or filled box by box.

const REGISTRY: ColumnRegistryEntry[] = [
  { id: "name", label: "Name", defaultVisible: true },
  { id: "number", label: "Nummer", defaultVisible: true, locked: true },
  { id: "email", label: "E-Mail", defaultVisible: false },
  { id: "city", label: "Ort", defaultVisible: true, auto: true },
];

function setup(registry = REGISTRY, start?: Partial<ColumnLayoutState>) {
  let current: ColumnLayoutState = { ...defaultColumnLayout(registry), ...start };
  function Harness() {
    const [layout, setLayout] = useState(current);
    current = layout;
    return <ColumnChooser registry={registry} layout={layout} onLayoutChange={setLayout} labels={FR_GRID_TOOLBAR_LABELS.columnChooser} />;
  }
  render(
    <MantineProvider theme={testTheme}>
      <Harness />
    </MantineProvider>,
  );
  const presets = screen.getByRole("group", { name: "Préréglages" });
  return {
    layout: () => current,
    choose: (name: string) => userEvent.click(within(presets).getByRole("button", { name })),
    ticked: () =>
      screen
        .getAllByRole("listitem")
        .filter((row) => (within(row).getByRole("checkbox") as HTMLInputElement).checked)
        .map((row) => row.textContent?.replace(/[▲▼]/g, "")),
  };
}

describe("ColumnChooser: Alle, Keine, Standard (KAN-946, FR-UI-02)", () => {
  it("«Alle» shows every column, an automatic one whatever the width", async () => {
    const { choose, ticked, layout } = setup();
    await choose("Toutes");
    expect(ticked()).toEqual(["Name", "Nummer", "E-Mail", "Ort"]);
    expect(layout()).toMatchObject({ hidden: [], shown: ["city"] });
  });

  it("«Keine» keeps the locked columns", async () => {
    const { choose, ticked } = setup();
    await choose("Aucune");
    expect(ticked()).toEqual(["Nummer"]);
  });

  it("«Keine» on a grid without a locked column keeps the first one, never an empty grid", async () => {
    const { choose, ticked } = setup(
      REGISTRY.map((entry) => ({ ...entry, locked: undefined })),
      { order: ["email", "name", "number", "city"], hidden: [] },
    );
    await choose("Aucune");
    expect(ticked()).toEqual(["E-Mail"]);
  });

  it("«Standard» shows the default columns again and leaves order, widths and pins alone", async () => {
    const { choose, ticked, layout } = setup(REGISTRY, {
      order: ["city", "name", "number", "email"],
      hidden: ["name", "city"],
      widths: { name: 300 },
      pinnedLeft: ["name"],
    });
    await choose("Par défaut");
    expect(ticked()).toEqual(["Ort", "Name", "Nummer"]);
    expect(layout()).toEqual({
      order: ["city", "name", "number", "email"],
      hidden: ["email"],
      shown: [],
      widths: { name: 300 },
      pinnedLeft: ["name"],
    });
  });

  it("applies to every column while the search narrows the list", async () => {
    const { choose, ticked } = setup();
    await userEvent.type(screen.getByPlaceholderText("Rechercher une colonne"), "ort");
    await choose("Aucune");
    await userEvent.clear(screen.getByPlaceholderText("Rechercher une colonne"));
    expect(ticked()).toEqual(["Nummer"]);
  });
});
