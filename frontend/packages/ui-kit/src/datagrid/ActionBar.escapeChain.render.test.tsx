// @vitest-environment jsdom
import { useState } from "react";
import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import { ActionBar } from "./ActionBar";
import { FR_ACTION_BAR_LABELS } from "../test/frenchLabels";
import { testTheme } from "../test/testTheme";

// KAN-1101 — UI/UX Specification § Keyboard: an open popup closes first, then Esc runs clear
// search → clear selection → close dialog. In the search box, the first Esc cleared the typed
// search and the second one went past the grid's selection to whatever encloses the grid, keeping
// the selection.

function Screen({ initialSearch, initialSelected, onOuterEscape }: { initialSearch: string; initialSelected: number; onOuterEscape: () => void }) {
  const [search, setSearch] = useState(initialSearch);
  const [selected, setSelected] = useState(initialSelected);
  return (
    <div
      onKeyDown={(e) => {
        if (e.key === "Escape" && !e.defaultPrevented) onOuterEscape();
      }}
    >
      <ActionBar
        searchValue={search}
        onSearchChange={setSearch}
        searchPlaceholder="Rechercher…"
        density="default"
        onDensityChange={() => {}}
        onRefresh={() => {}}
        selection={{ count: selected, onClear: () => setSelected(0) }}
        labels={FR_ACTION_BAR_LABELS}
      />
      <output data-testid="selected">{selected}</output>
    </div>
  );
}

function renderScreen(initialSearch: string, initialSelected: number) {
  const outer: string[] = [];
  render(
    <MantineProvider theme={testTheme}>
      <Screen initialSearch={initialSearch} initialSelected={initialSelected} onOuterEscape={() => outer.push("closed")} />
    </MantineProvider>,
  );
  return outer;
}

describe("the action bar's search keeps § Keyboard's Esc chain (KAN-1101)", () => {
  it("Esc clears the search, the next Esc the selection, and only the third reaches what encloses the grid", async () => {
    const user = userEvent.setup();
    const outer = renderScreen("golf", 2);
    const search = screen.getByPlaceholderText("Rechercher…");
    expect(search).toHaveFocus();

    await user.keyboard("{Escape}");
    expect(search).toHaveValue("");
    expect(screen.getByTestId("selected")).toHaveTextContent("2");
    expect(outer).toEqual([]);

    await user.keyboard("{Escape}");
    expect(screen.getByTestId("selected")).toHaveTextContent("0");
    expect(outer).toEqual([]);

    await user.keyboard("{Escape}");
    expect(outer).toEqual(["closed"]);
  });

  it("with no selection, an Esc on an empty search is left to what encloses the grid", async () => {
    const user = userEvent.setup();
    const outer = renderScreen("", 0);

    await user.keyboard("{Escape}");
    expect(outer).toEqual(["closed"]);
  });
});
