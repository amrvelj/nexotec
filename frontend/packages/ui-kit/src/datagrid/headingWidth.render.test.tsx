// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { DataGrid, type DataGridProps } from "./DataGrid";
import { columnWidthForBadge } from "./charWidth";
import { columnWidthForHeading } from "./headingWidth";
import type { GridColumnDef } from "./types";
import { FR_DATA_GRID_LABELS } from "../test/frenchLabels";

// KAN-1833: a sized column is never narrower than its heading, in whatever language. jsdom lays nothing out: that
// the headings really stand inside their cells, in every UI language, is the layout lane's (stockListNewGrid).

interface Car {
  id: string;
}

const column = (id: string, header: string, meta: GridColumnDef<Car>["meta"]): GridColumnDef<Car> => ({
  id, header, cell: ({ row }) => row.original.id, meta,
});

function widthsOf(columns: GridColumnDef<Car>[], props: Partial<DataGridProps<Car>> = {}) {
  render(
    <DataGrid<Car>
      columns={columns} rows={[{ id: "L-1" }]} getRowId={(r) => r.id} sort={[]} onSortChange={() => {}} density="default"
      loading={false} fetchingNextPage={false} hasNextPage={false} onLoadMore={() => {}} total={1} totalIsEstimate={false}
      isFiltered={false} labels={FR_DATA_GRID_LABELS} emptyState={{ icon: null, title: "", description: "" }} {...props}
    />,
  );
  return screen.getAllByRole("columnheader").map((h) => parseFloat(h.style.width));
}

describe("a sized column's heading (KAN-1833)", () => {
  it("widens the column to a heading its width is too narrow for, and leaves the others", () => {
    const [long, short] = widthsOf([
      column("days", "Giorni a magazzino", { width: 128, align: "right" }),
      column("site", "Sede", { width: 116 }),
    ]);
    expect(long).toBe(columnWidthForHeading("Giorni a magazzino", { align: "right" }));
    expect(long).toBeGreaterThan(128);
    expect(short).toBe(116);
  });

  it("keeps room for the sort sign, from the list's sortable fields or the column's own", () => {
    const plain = columnWidthForHeading("Reservation");
    const sortable = columnWidthForHeading("Reservation", { sortable: true });
    expect(sortable).toBe(plain + 18);
    const reservation = [column("reservationState", "Reservation", { width: 60 })];
    expect(widthsOf(reservation, { sortableFields: new Set(["reservationState"]) })).toEqual([sortable]);
  });

  it("leaves a column the user dragged as it was left", () => {
    const widths = widthsOf([column("days", "Giorni a magazzino", { width: 128 })], {
      columnLayout: { order: ["days"], hidden: [], widths: { days: 90 }, pinnedLeft: [] },
      onColumnLayoutChange: () => {},
    });
    expect(widths).toEqual([90]);
  });

  it("counts an accented capital as its letter and is never under the widths a browser measured", () => {
    expect(columnWidthForHeading("Réservation")).toBe(columnWidthForHeading("Reservation"));
    // Measured in Chromium at 11 px bold, 0.7 px spacing, with the sort sign: the wider of Liberation Sans and Inter.
    for (const [label, drawn] of [["Reservation", 103.3], ["N. di magazzino", 125.2], ["Stato di magazzino", 151.8], ["Effektivpreis", 113.3], ["km", 37.6]] as const) {
      const text = columnWidthForHeading(label, { sortable: true }) - 14;
      expect(text, label).toBeGreaterThan(drawn);
      expect(text - drawn, label).toBeLessThan(8);
    }
  });
});

describe("columnWidthForBadge", () => {
  it("goes by the longest text the badge can carry, whichever the rows show", () => {
    const longest = columnWidthForBadge(["Immatriculation journalière"]);
    expect(columnWidthForBadge(["Neuf", "Immatriculation journalière", "Occasion"])).toBe(longest);
    expect(longest).toBeGreaterThan(columnWidthForBadge(["Tageszulassung", "Neu"]));
  });
});
