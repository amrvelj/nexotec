// @vitest-environment jsdom
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { createEvent, fireEvent, render, screen, within } from "@testing-library/react";
import { MantineProvider } from "@mantine/core";
import { testTheme } from "../test/testTheme";
import { ColumnConfigPanel, type ColumnConfigPanelLabels } from "./ColumnConfigPanel";
import { defaultColumnLayout, type ColumnLayoutState, type ColumnRegistryEntry } from "./columnLayout";

// KAN-1132 — the panel's rows are memoised and their handlers stable: a
// layout change re-renders only the rows whose own state changed, and every
// action still applies to the layout the panel shows now, never to the one a
// row rendered with.

const REGISTRY: ColumnRegistryEntry[] = [
  { id: "number", label: "Nummer", defaultVisible: true, locked: true },
  { id: "name", label: "Name", defaultVisible: true },
  { id: "email", label: "E-Mail", defaultVisible: false },
  { id: "phone", label: "Telefon", defaultVisible: false },
  { id: "city", label: "Ort", defaultVisible: true },
];

function labels(): ColumnConfigPanelLabels {
  return {
    trigger: "Spalten",
    search: "Suchen",
    reset: "Zurücksetzen",
    presets: "Vorlagen",
    lockedTooltip: "Fixiert",
    pin: "Anheften",
    unpin: "Lösen",
    moveUp: vi.fn((label: string) => `${label} nach oben`),
    moveDown: (label: string) => `${label} nach unten`,
  };
}

function Harness({ L, onLayout }: { L: ColumnConfigPanelLabels; onLayout: (layout: ColumnLayoutState) => void }) {
  const [layout, setLayout] = useState(() => defaultColumnLayout(REGISTRY));
  return (
    <ColumnConfigPanel
      registry={REGISTRY}
      layout={layout}
      onLayoutChange={(next) => {
        onLayout(next);
        setLayout(next);
      }}
      labels={L}
    />
  );
}

function setup() {
  const L = labels();
  const layouts: ColumnLayoutState[] = [];
  render(
    <MantineProvider theme={testTheme}>
      <Harness L={L} onLayout={(layout) => layouts.push(layout)} />
    </MantineProvider>
  );
  fireEvent.click(screen.getByRole("button", { name: "Spalten" }));
  const list = screen.getByRole("list");
  const row = (label: string) => within(list).getAllByRole("listitem").find((item) => item.textContent?.includes(label))!;
  return { L, layouts, list, row, last: () => layouts.at(-1)! };
}

describe("ColumnConfigPanel — rows (KAN-1132)", () => {
  it("re-renders only the toggled row on a layout change", () => {
    const { L, row } = setup();
    const moveUp = vi.mocked(L.moveUp);
    moveUp.mockClear();

    fireEvent.click(within(row("E-Mail")).getByRole("checkbox"));

    // Each row names its «up» button when it renders: one call is one row.
    expect(moveUp.mock.calls).toEqual([["E-Mail"]]);
    expect(within(row("E-Mail")).getByRole("checkbox")).toBeChecked();
  });

  it("applies each action to the current layout, not to the one a row last rendered with", () => {
    const { row, last } = setup();

    fireEvent.click(within(row("E-Mail")).getByRole("checkbox"));
    // The «Telefon» row did not re-render on that toggle; its click still
    // starts from the layout in which «E-Mail» is shown.
    fireEvent.click(within(row("Telefon")).getByRole("checkbox"));
    expect(last().hidden).toEqual([]);

    fireEvent.click(within(row("Name")).getByRole("button", { name: "Anheften" }));
    fireEvent.click(within(row("Ort")).getByRole("button", { name: "Anheften" }));
    expect(last().pinnedLeft).toEqual(["name", "city"]);
    expect(within(row("Name")).getByRole("button", { name: "Lösen" })).toHaveAttribute("aria-pressed", "true");

    fireEvent.click(within(row("Ort")).getByRole("button", { name: "Ort nach oben" }));
    fireEvent.click(within(row("Ort")).getByRole("button", { name: "Ort nach oben" }));
    expect(last().order).toEqual(["number", "name", "city", "email", "phone"]);
    fireEvent.click(within(row("Nummer")).getByRole("button", { name: "Nummer nach unten" }));
    expect(last().order).toEqual(["name", "number", "city", "email", "phone"]);
  });

  it("drops a dragged row before the row it is dropped on", () => {
    const { list, row, last } = setup();

    fireEvent.dragStart(row("Telefon"));
    expect(row("Telefon")).toHaveStyle({ opacity: "0.4" });
    const drop = createEvent.drop(row("Name"));
    fireEvent(row("Name"), drop);

    expect(last().order).toEqual(["number", "phone", "name", "email", "city"]);
    expect(within(list).getAllByRole("listitem").map((item) => item.textContent?.replace(/[▲▼]/g, ""))).toEqual([
      "Nummer",
      "Telefon",
      "Name",
      "E-Mail",
      "Ort",
    ]);
    expect(row("Telefon")).toHaveStyle({ opacity: "1" });
  });
});
