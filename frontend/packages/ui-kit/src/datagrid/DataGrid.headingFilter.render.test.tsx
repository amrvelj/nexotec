// @vitest-environment jsdom
import { useState } from "react";
import { beforeAll, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import { DataGrid, type HeadingFilters } from "./DataGrid";
import { FILTER_SIGN_Z, PINNED_HEADING_Z } from "./DataGridHeader";
import { FilterEditor } from "./FilterEditor";
import type { FilterFieldDef, FilterPredicate } from "./filterPredicate";
import type { GridColumnDef, SortSpec } from "./types";
import { FR_DATA_GRID_LABELS, FR_DATE_INPUT_LABELS, FR_FILTER_EDITOR_LABELS, FR_HEADING_FILTER_LABELS } from "../test/frenchLabels";
import { testTheme } from "../test/testTheme";

// KAN-1204 PR 3d (ADR-377 (2)): each filterable heading's slim sign opens the one filter editor in a
// popover; the whole heading still sorts; a filtered heading is marked; Tab reaches the sign and
// Escape returns the focus to it. Labels are French: a string the kit ships of its own would show.

vi.mock("@tanstack/react-virtual", () => ({
  useVirtualizer: ({ count, estimateSize }: { count: number; estimateSize: () => number }) => {
    const size = estimateSize();
    return {
      getVirtualItems: () => Array.from({ length: count }, (_, index) => ({ index, key: index, start: index * size, size })),
      getTotalSize: () => count * size,
      measure: () => {},
      scrollToIndex: () => {},
    };
  },
}));

interface Row {
  id: string;
  status: string;
  km: number;
  model: string;
}

const columns: GridColumnDef<Row>[] = [
  { id: "id", header: "NUMÉRO", cell: ({ row }) => row.original.id, meta: { pinned: "left" } },
  { id: "status", header: "STATUT", cell: ({ row }) => row.original.status, meta: { columnLabel: "Statut" } },
  { id: "km", header: "KM", cell: ({ row }) => row.original.km, meta: { align: "right" } },
  { id: "model", header: "MODÈLE", cell: ({ row }) => row.original.model },
];
const ROWS: Row[] = [{ id: "S-1", status: "new", km: 10, model: "Golf" }];
const STATUS: FilterFieldDef = {
  id: "status",
  label: "Statut",
  type: "select",
  conditions: ["is", "isNot", "in"],
  options: [
    { value: "new", label: "Neuf" },
    { value: "used", label: "Occasion" },
    { value: "demo", label: "Démo" },
  ],
};
const KM: FilterFieldDef = { id: "km", label: "km", type: "number", conditions: ["atLeast", "atMost", "between"] };
const MODEL: FilterFieldDef = { id: "model", label: "Modèle", type: "text", conditions: ["contains"] };
const FIELDS = [STATUS, KM, MODEL];
const BOUGHT: FilterFieldDef = { id: "model", label: "Acheté", type: "date", conditions: ["atLeast", "atMost", "between"] };

function Grid({
  onSort,
  start = [],
  seen,
  fields = FIELDS,
}: {
  onSort: (s: SortSpec[]) => void;
  start?: FilterPredicate[];
  seen?: (p: FilterPredicate[]) => void;
  fields?: FilterFieldDef[];
}) {
  const [predicates, setPredicates] = useState<FilterPredicate[]>(start);
  seen?.(predicates);
  const [sort, setSort] = useState<SortSpec[]>([]);
  const headingFilters: HeadingFilters = {
    columnIds: new Set(fields.map((f) => f.id)),
    filteredIds: new Set(predicates.map((p) => p.fieldId)),
    renderEditor: (columnId, onClose) => {
      const field = fields.find((f) => f.id === columnId)!;
      return (
        <FilterEditor
          field={field}
          predicate={predicates.find((p) => p.fieldId === columnId)}
          onChange={(next) => setPredicates((ps) => [...ps.filter((p) => p.fieldId !== columnId), ...(next ? [next] : [])])}
          onClose={onClose}
          labels={FR_FILTER_EDITOR_LABELS}
        />
      );
    },
    labels: FR_HEADING_FILTER_LABELS,
  };
  return (
    <DataGrid<Row>
      columns={columns}
      rows={ROWS}
      getRowId={(r) => r.id}
      sort={sort}
      onSortChange={(next) => {
        setSort(next);
        onSort(next);
      }}
      sortableFields={new Set(["id", "status", "km"])}
      density="default"
      loading={false}
      fetchingNextPage={false}
      hasNextPage={false}
      onLoadMore={() => {}}
      total={1}
      totalIsEstimate={false}
      isFiltered={predicates.length > 0}
      headingFilters={headingFilters}
      labels={FR_DATA_GRID_LABELS}
      emptyState={{ icon: null, title: "", description: "" }}
    />
  );
}

function renderGrid(start?: FilterPredicate[], fields?: FilterFieldDef[]) {
  const onSort = vi.fn();
  let latest: FilterPredicate[] = [];
  render(
    <MantineProvider theme={testTheme}>
      <Grid onSort={onSort} start={start} fields={fields} seen={(p) => (latest = p)} />
    </MantineProvider>,
  );
  return { onSort, filters: () => latest };
}

// Named by its label alone: the sign's name inside it is no part of the column's name.
const heading = (name: string) => screen.getByRole("columnheader", { name });

describe("DataGrid — a heading's filter sign (KAN-1204 PR 3d)", () => {
  it("puts a sign on each filterable heading only, named for its column", () => {
    renderGrid();
    expect(within(heading("STATUT")).getByRole("button", { name: "Filtrer, trier, masquer : Statut" })).toBeTruthy();
    expect(within(heading("KM")).getByRole("button", { name: "Filtrer, trier, masquer : KM" })).toBeTruthy();
    expect(within(heading("NUMÉRO")).queryByRole("button")).toBeNull();
  });

  it("opens the editor for its column without sorting; the rest of the heading sorts", async () => {
    const user = userEvent.setup();
    const { onSort } = renderGrid();
    await user.click(screen.getByRole("button", { name: "Filtrer, trier, masquer : Statut" }));
    expect(await screen.findByRole("group", { name: "Statut" })).toBeTruthy();
    expect(onSort).not.toHaveBeenCalled();
    await user.click(screen.getByRole("checkbox", { name: "Occasion" }));
    expect(onSort).not.toHaveBeenCalled();
    await user.keyboard("{Escape}");
    await user.click(heading("STATUT"));
    expect(onSort).toHaveBeenCalledWith([{ field: "status", direction: "asc" }]);
  });

  it("marks a filtered heading and names its sign «change the filter»", async () => {
    const user = userEvent.setup();
    renderGrid();
    expect(heading("STATUT").hasAttribute("data-filtered")).toBe(false);
    await user.click(screen.getByRole("button", { name: "Filtrer, trier, masquer : Statut" }));
    await user.click(await screen.findByRole("checkbox", { name: "Neuf" }));
    expect(heading("STATUT").getAttribute("data-filtered")).toBe("true");
    expect(within(heading("STATUT")).getByRole("button", { name: "Modifier le filtre : Statut" })).toBeTruthy();
  });

  it("is a Tab stop after its heading; Enter opens it, never sorts; Escape closes and returns the focus", async () => {
    const user = userEvent.setup();
    const { onSort } = renderGrid();
    heading("STATUT").focus();
    await user.tab();
    const sign = screen.getByRole("button", { name: "Filtrer, trier, masquer : Statut" });
    expect(document.activeElement).toBe(sign);
    await user.keyboard("{Enter}");
    expect(await screen.findByRole("group", { name: "Statut" })).toBeTruthy();
    expect(onSort).not.toHaveBeenCalled();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("group", { name: "Statut" })).toBeNull());
    expect(document.activeElement).toBe(sign);
  });

  it("follows every edit while open: a set keeps each value ticked, a text takes every letter (review of 15617d6)", async () => {
    const user = userEvent.setup();
    const { filters } = renderGrid();
    await user.click(screen.getByRole("button", { name: "Filtrer, trier, masquer : Statut" }));
    for (const value of ["Neuf", "Occasion", "Démo"]) await user.click(await screen.findByRole("checkbox", { name: value }));
    expect(["Neuf", "Occasion", "Démo"].map((v) => (screen.getByRole("checkbox", { name: v }) as HTMLInputElement).checked)).toEqual([true, true, true]);
    expect(filters().find((p) => p.fieldId === "status")?.values).toEqual(["new", "used", "demo"]);
    await user.keyboard("{Escape}");
    await user.click(screen.getByRole("button", { name: "Filtrer, trier, masquer : MODÈLE" }));
    await user.type(await screen.findByRole("textbox", { name: "Modèle contient" }), "golf");
    expect((screen.getByRole("textbox", { name: "Modèle contient" }) as HTMLInputElement).value).toBe("golf");
    expect(filters().find((p) => p.fieldId === "model")?.value).toBe("golf");
  });

  it("keeps its sign below the pinned headings, so a column scrolled under one never covers it (review of 5fd8fa1)", () => {
    renderGrid();
    expect(FILTER_SIGN_Z).toBeLessThan(PINNED_HEADING_Z);
    expect(heading("NUMÉRO").style.zIndex).toBe(String(PINNED_HEADING_Z));
    expect((within(heading("STATUT")).getByRole("button") as HTMLElement).style.zIndex).toBe(String(FILTER_SIGN_Z));
  });

  it("keeps Home and End on a button in the editor from moving the grid (review of 5fd8fa1)", async () => {
    const user = userEvent.setup();
    renderGrid();
    await user.click(screen.getByRole("button", { name: "Filtrer, trier, masquer : Statut" }));
    const close = await screen.findByRole("button", { name: "Fermer" });
    // `false` would mean the grid took the key (its Home/End scroll calls preventDefault).
    expect(fireEvent.keyDown(close, { key: "Home" })).toBe(true);
    expect(fireEvent.keyDown(close, { key: "End" })).toBe(true);
  });

  it("puts the sign at the edge opposite the heading text, with room for it there", () => {
    renderGrid();
    const left = within(heading("STATUT")).getByRole("button") as HTMLElement;
    const right = within(heading("KM")).getByRole("button") as HTMLElement;
    expect([left.style.right, left.style.left]).toEqual(["3px", ""]);
    expect([right.style.left, right.style.right]).toEqual(["0px", ""]);
    expect(heading("STATUT").style.paddingRight).toContain("19px");
    expect(heading("KM").style.paddingLeft).toContain("19px");
  });
});

describe("a day bound's calendar inside a heading's editor (KAN-1692)", () => {
  beforeAll(() => import("../components/DateCalendar"));

  it("a pick and an Escape stay in the calendar; the next Escape closes the editor and returns to the sign", async () => {
    const user = userEvent.setup();
    const { onSort, filters } = renderGrid([], [BOUGHT]);
    const sign = () => within(heading("MODÈLE")).getByRole("button");
    await user.click(sign());
    const low = await screen.findByLabelText<HTMLInputElement>("au moins");
    await user.type(low, "12.03.2026{ArrowDown}");
    await user.click(await screen.findByRole("button", { name: "vendredi 20 mars 2026" }));
    expect(filters()).toMatchObject([{ condition: "atLeast", value: "2026-03-20" }]);
    expect(screen.getByRole("group", { name: "Acheté" })).toBeTruthy();
    await user.keyboard("{ArrowDown}");
    await waitFor(() => expect(document.activeElement?.closest('[role="dialog"]')?.getAttribute("aria-label")).toBe(FR_DATE_INPUT_LABELS.calendar));
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: FR_DATE_INPUT_LABELS.calendar })).toBeNull());
    expect(screen.getByRole("group", { name: "Acheté" })).toBeTruthy();
    expect(document.activeElement).toBe(low);
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("group", { name: "Acheté" })).toBeNull());
    expect(document.activeElement).toBe(sign());
    expect(onSort).not.toHaveBeenCalled();
  });
});
