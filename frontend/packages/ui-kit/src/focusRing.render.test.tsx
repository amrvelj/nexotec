// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { Button, MantineProvider } from "@mantine/core";
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { RowMenu } from "./components/RowMenu";
import { Picker } from "./components/Picker";
import { GridToolbar } from "./datagrid/GridToolbar";
import { FR_GRID_TOOLBAR_LABELS } from "./test/frenchLabels";
import { testTheme } from "./test/testTheme";

// KAN-946 (2): the grid's row menu «⋯» and the search inputs showed the browser's own (orange)
// focus outline — or none, where an inline `outline: none` removed it — instead of the
// `focus.ring` token. `focusRing.css` applies the token to every focusable element Mantine does
// not draw a focus for itself. jsdom has no `:focus-visible` heuristics of its own; it matches the
// pseudo-class like `:focus`, which is enough to check that the cascade reaches each element.

const here = dirname(fileURLToPath(import.meta.url));
const focusRingCss = readFileSync(resolve(here, "focusRing.css"), "utf8");
const tokensCss = readFileSync(resolve(here, "tokens.css"), "utf8");

const RING = "0 0 0 1px var(--focus-bd), var(--focus-ring)";

let style: HTMLStyleElement;
beforeEach(() => {
  style = document.createElement("style");
  style.textContent = focusRingCss;
  document.head.appendChild(style);
});
afterEach(() => {
  style.remove();
  cleanup();
});

const wrap = (ui: React.ReactNode) => render(<MantineProvider theme={testTheme}>{ui}</MantineProvider>);

// Elements are found by label, placeholder or text, not by role: a role query reads every
// candidate's computed style, and jsdom keeps that answer across a focus change.
function ringOf(element: HTMLElement): string {
  element.focus();
  expect(document.activeElement).toBe(element);
  return getComputedStyle(element).boxShadow;
}

describe("focus.ring on the kit's plain focusable elements (KAN-946)", () => {
  it("the stylesheet uses the focus tokens and removes the browser's outline", () => {
    expect(focusRingCss).toMatch(/:focus-visible/);
    expect(focusRingCss).toContain("var(--focus-ring)");
    expect(focusRingCss).toContain("var(--focus-bd)");
    expect(focusRingCss).toMatch(/outline:\s*none/);
    // The tokens it names exist.
    expect(tokensCss).toMatch(/--focus-ring:/);
    expect(tokensCss).toMatch(/--focus-bd:/);
  });

  it("the data grid's row menu «⋯» shows the token when focused", () => {
    wrap(<RowMenu ariaLabel="Aktionen" groups={{ navigate: [{ label: "Öffnen", icon: null, onClick: () => {} }] }} />);
    expect(ringOf(screen.getByLabelText("Aktionen"))).toBe(RING);
  });

  it("the Picker's search shows the token when focused", () => {
    wrap(<Picker rows={[]} query="" onQueryChange={() => {}} onSelect={() => {}} inputLabel="Kontakt suchen" emptyLabel="–" autoFocus={false} />);
    expect(ringOf(screen.getByLabelText("Kontakt suchen"))).toBe(RING);
  });

  // The toolbar's search rings its whole box from its own focus state (GridToolbar.render.test.tsx);
  // its buttons are plain elements this rule reaches.
  it("the toolbar line's «Affichage» button shows the token when focused", () => {
    wrap(
      <GridToolbar
        views={[]}
        activeViewId={null}
        onSelectView={() => {}}
        density="default"
        onDensityChange={() => {}}
        onRefresh={() => {}}
        labels={FR_GRID_TOOLBAR_LABELS}
      />,
    );
    expect(ringOf(screen.getByText(FR_GRID_TOOLBAR_LABELS.view).closest("button") as HTMLElement)).toBe(RING);
  });

  it("leaves a Mantine component's own focus style alone", () => {
    wrap(<Button>Speichern</Button>);
    expect(ringOf(screen.getByText("Speichern").closest("button") as HTMLElement)).not.toBe(RING);
  });
});
