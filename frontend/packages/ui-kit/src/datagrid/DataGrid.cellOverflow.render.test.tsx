// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { DataGrid } from "./DataGrid";
import type { GridColumnDef } from "./types";
import { resolvedLength } from "../test/resolvedLength";
import { FR_DATA_GRID_LABELS } from "../test/frenchLabels";

// jsdom has no layout (see DataGrid.rowActivate.render.test.tsx): render
// every row instead of letting TanStack Virtual window down to none.
vi.mock("@tanstack/react-virtual", () => ({
  useVirtualizer: ({ count, estimateSize }: { count: number; estimateSize: () => number }) => {
    const size = estimateSize();
    return {
      getVirtualItems: () =>
        Array.from({ length: count }, (_, index) => ({ index, key: index, start: index * size, size })),
      getTotalSize: () => count * size,
      measure: () => {},
    };
  },
}));

// KAN-1178 (E2E 2026-12-15, KAN-956 F1) — a plain cell's text was cut
// mid-character with no «…»: the cell carried `text-overflow: ellipsis`, but
// its text sat in an inner block whose own overflow was visible, and an
// ellipsis is drawn only by the box whose inline content overflows. The
// inner block now clips with its own ellipsis and, when cut, names its full
// text on hover. A VIN column fits its 17 characters by default
// (`meta.fitChars`), and the grid's scroll area shows its horizontal
// scrollbar (`dg-scroll`, datagrid.css) instead of an overlay one that hides.
//
// jsdom measures nothing: `scrollWidth`/`clientWidth` are stubbed per text.

interface Row {
  id: string;
  vin: string;
  role: string;
}

const columns: GridColumnDef<Row>[] = [
  { id: "id", header: "ID", cell: ({ row }) => row.original.id },
  { id: "vin", header: "VIN", cell: ({ row }) => row.original.vin, meta: { mono: true, fitChars: 17 } },
  { id: "role", header: "RUOLO", cell: ({ row }) => row.original.role },
];

const CUT = "Consulente ricambi";
let scrollWidth: PropertyDescriptor | undefined;
let clientWidth: PropertyDescriptor | undefined;
beforeEach(() => {
  scrollWidth = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "scrollWidth");
  clientWidth = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "clientWidth");
  Object.defineProperty(HTMLElement.prototype, "scrollWidth", {
    configurable: true,
    get(this: HTMLElement) {
      return this.textContent === CUT ? 160 : 0;
    },
  });
  Object.defineProperty(HTMLElement.prototype, "clientWidth", {
    configurable: true,
    get(this: HTMLElement) {
      return this.textContent === CUT ? 92 : 0;
    },
  });
});
afterEach(() => {
  for (const [name, descriptor] of [
    ["scrollWidth", scrollWidth],
    ["clientWidth", clientWidth],
  ] as const) {
    if (descriptor) Object.defineProperty(HTMLElement.prototype, name, descriptor);
    else delete (HTMLElement.prototype as unknown as Record<string, unknown>)[name];
  }
});

function grid(withColumns: GridColumnDef<Row>[] = columns) {
  return (
    <DataGrid<Row>
      columns={withColumns}
      rowHref={(r) => `/users/${r.id}`}
      rows={[
        { id: "U-1", vin: "WVWZZZ1KZAW000001", role: CUT },
        { id: "U-2", vin: "WVWZZZ1KZAW000002", role: "Tecnico" },
      ]}
      getRowId={(r) => r.id}
      sort={[]}
      onSortChange={() => {}}
      density="default"
      loading={false}
      fetchingNextPage={false}
      hasNextPage={false}
      onLoadMore={() => {}}
      total={2}
      totalIsEstimate={false}
      isFiltered={false}
      labels={FR_DATA_GRID_LABELS}
      emptyState={{ icon: null, title: "", description: "" }}
    />
  );
}

function stubRect(element: HTMLElement, rect: { left: number; right: number; top: number; bottom: number }) {
  element.getBoundingClientRect = () => ({ ...rect, x: rect.left, y: rect.top, width: rect.right - rect.left, height: rect.bottom - rect.top, toJSON: () => rect });
}

const rowLink = (inside: HTMLElement) =>
  inside.closest('[role="row"]')?.querySelector(":scope > a.dg-row-link") as HTMLElement;

/** The element holding the cell's text — the box that must draw the «…». */
const textBox = (text: string) => screen.getByText(text) as HTMLElement;

describe("DataGrid — a plain cell that does not fit ends in «…» (KAN-1178)", () => {
  it("the box holding the text clips with an ellipsis on one line", () => {
    render(grid());
    const box = textBox(CUT);
    expect(box.closest('[role="cell"]')).not.toBe(box);
    expect(box.style.overflow).toBe("hidden");
    expect(box.style.textOverflow).toBe("ellipsis");
    expect(box.style.whiteSpace).toBe("nowrap");
  });

  it("on the row link over a cut text, the link names the full text; over a text that fits, no tooltip", () => {
    render(grid());
    const cut = textBox(CUT);
    const whole = textBox("Tecnico");
    // The cut text sits at x 300–392 in row 1, the whole one in row 2.
    stubRect(cut, { left: 300, right: 392, top: 0, bottom: 40 });
    stubRect(whole, { left: 300, right: 392, top: 40, bottom: 80 });
    const link1 = rowLink(cut);
    // The unpinned cells lie under the row's link: the pointer is on the link.
    fireEvent.mouseMove(link1, { clientX: 320, clientY: 20 });
    expect(link1.getAttribute("title")).toBe(CUT);
    // Over another cell of the same row: no tooltip left behind.
    fireEvent.mouseMove(link1, { clientX: 50, clientY: 20 });
    expect(link1.hasAttribute("title")).toBe(false);
    const link2 = rowLink(whole);
    fireEvent.mouseMove(link2, { clientX: 320, clientY: 60 });
    expect(link2.hasAttribute("title")).toBe(false);
  });

  it("a pinned cell's cut text, which paints above the link, names itself", () => {
    render(grid([{ ...columns[2], meta: { pinned: "left" } }]));
    const cut = textBox(CUT);
    fireEvent.mouseMove(cut, { clientX: 10, clientY: 10 });
    expect(cut.getAttribute("title")).toBe(CUT);
  });

  it("a VIN column (fitChars 17) is wide enough for 17 characters of its font by default", () => {
    render(grid());
    const cell = screen.getByText("WVWZZZ1KZAW000001").closest('[role="cell"]') as HTMLElement;
    // 17 × 0.61 em of 14 px mono, plus the cell's 28 px of padding: above the 120 px floor.
    expect(resolvedLength(cell, "minWidth")).toBe(`${Math.ceil(17 * 14 * 0.61) + 28}px`);
    expect(resolvedLength(screen.getByRole("columnheader", { name: "VIN" }), "minWidth")).toBe(resolvedLength(cell, "minWidth"));
  });

  it("the scroll area carries the class that keeps its horizontal scrollbar visible", () => {
    render(grid());
    expect(screen.getByRole("table").parentElement?.classList.contains("dg-scroll")).toBe(true);
  });
});
