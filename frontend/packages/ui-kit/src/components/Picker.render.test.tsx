// @vitest-environment jsdom
import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { MantineProvider } from "@mantine/core";
import { Picker, type PickerRow } from "./Picker";
import { testTheme } from "../test/testTheme";

// KAN-920 — a search-backed picker opened with nothing typed said «Keine
// Treffer» before any search ran. With a `promptLabel` it asks for a search
// term until one is typed; then an empty result says `emptyLabel`.

afterEach(cleanup);

function renderPicker(query: string, rows: PickerRow[] = [], { prompt = true }: { prompt?: boolean } = {}) {
  render(
    <MantineProvider theme={testTheme}>
      <Picker rows={rows} query={query} onQueryChange={() => {}} onSelect={() => {}} emptyLabel="Keine Treffer" promptLabel={prompt ? "Suchbegriff eingeben" : undefined} />
    </MantineProvider>,
  );
}

describe("Picker — the empty state before a search (KAN-920)", () => {
  it("asks for a search term while nothing is typed", () => {
    renderPicker("");
    expect(screen.getByText("Suchbegriff eingeben")).toBeInTheDocument();
    expect(screen.queryByText("Keine Treffer")).toBeNull();
  });

  it("asks for one when only blanks are typed", () => {
    renderPicker("   ");
    expect(screen.getByText("Suchbegriff eingeben")).toBeInTheDocument();
  });

  it("says «no matches» once a search found nothing", () => {
    renderPicker("Muster");
    expect(screen.getByText("Keine Treffer")).toBeInTheDocument();
    expect(screen.queryByText("Suchbegriff eingeben")).toBeNull();
  });

  it("keeps the empty label for a fixed-list picker that has no prompt", () => {
    renderPicker("", [], { prompt: false });
    expect(screen.getByText("Keine Treffer")).toBeInTheDocument();
  });

  it("shows the rows a picker offers before a search, not the prompt", () => {
    renderPicker("", [{ id: "1", label: "Hans Muster" }]);
    expect(screen.getByText("Hans Muster")).toBeInTheDocument();
    expect(screen.queryByText("Suchbegriff eingeben")).toBeNull();
  });
});

describe("Picker — busy while the caller's search runs (KAN-1213)", () => {
  it("marks its list busy while loading, and not once the rows are in", () => {
    render(
      <MantineProvider theme={testTheme}>
        <Picker rows={[]} query="Mu" loading onQueryChange={() => {}} onSelect={() => {}} emptyLabel="Keine Treffer" />
      </MantineProvider>,
    );
    expect(screen.getByRole("listbox").getAttribute("aria-busy")).toBe("true");
    cleanup();
    renderPicker("Mu", [{ id: "c-1", label: "Laura Muster" }]);
    expect(screen.getByRole("listbox").hasAttribute("aria-busy")).toBe(false);
  });
});
