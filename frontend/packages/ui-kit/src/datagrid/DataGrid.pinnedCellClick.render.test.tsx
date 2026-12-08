// @vitest-environment jsdom
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { MantineProvider } from "@mantine/core";
import { testTheme } from "../test/testTheme";
import { DataGrid } from "./DataGrid";
import type { GridColumnDef } from "./types";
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

// KAN-946 — the pinned identifier cell is `position: sticky`, so it paints
// above the row link: a click on «K-000002» opened nothing in Contacts and
// Stock while every other cell opened the record. The row now hands such a
// click to its link (modifier keys kept); the row menu and the selection
// checkbox keep their own clicks.

interface Row {
  id: string;
  name: string;
}

const columns: GridColumnDef<Row>[] = [
  { id: "id", header: "NUMÉRO", cell: ({ row }) => row.original.id, meta: { pinned: "left" } },
  { id: "name", header: "NOM", cell: ({ row }) => row.original.name },
];

function setup() {
  const opened: { to: string; ctrlKey: boolean }[] = [];
  const RecordingLink = ({ to, children, className, style }: { to: string; children?: React.ReactNode; className?: string; style?: React.CSSProperties }) => (
    <a
      href={to}
      className={className}
      style={style}
      onClick={(event) => {
        event.preventDefault();
        opened.push({ to, ctrlKey: event.ctrlKey });
      }}
    >
      {children}
    </a>
  );
  const onSelectionChange = vi.fn();
  const onMenuItem = vi.fn();
  render(
    <MantineProvider theme={testTheme}>
      <DataGrid<Row>
        columns={columns}
        rows={[{ id: "K-000002", name: "Müller Hans" }]}
        getRowId={(r) => r.id}
        rowHref={(r) => `/contacts/${r.id}`}
        linkComponent={RecordingLink}
        rowActions={() => ({ destructive: [{ label: "Archiver", icon: null, onClick: onMenuItem }] })}
        selection={{
          selectedIds: new Set<string>(),
          onSelectionChange,
          selectAllLabel: "Tout sélectionner",
          selectRowLabel: (row: Row) => `Sélectionner ${row.id}`,
        }}
        sort={[]}
        onSortChange={() => {}}
        density="default"
        loading={false}
        fetchingNextPage={false}
        hasNextPage={false}
        onLoadMore={() => {}}
        total={1}
        totalIsEstimate={false}
        isFiltered={false}
        labels={FR_DATA_GRID_LABELS}
        emptyState={{ icon: null, title: "", description: "" }}
      />
    </MantineProvider>,
  );
  return { opened, onSelectionChange };
}

describe("DataGrid — a click on the pinned identifier cell opens the record (KAN-946)", () => {
  it("clicking the pinned identifier opens the row's record", () => {
    const { opened } = setup();
    const pinned = screen.getByText("K-000002").closest('[role="cell"]') as HTMLElement;
    expect(pinned.style.position).toBe("sticky");
    fireEvent.click(screen.getByText("K-000002"));
    expect(opened).toEqual([{ to: "/contacts/K-000002", ctrlKey: false }]);
  });

  it("a Ctrl-click on it reaches the link with the modifier (a new tab)", () => {
    const { opened } = setup();
    fireEvent.click(screen.getByText("K-000002"), { ctrlKey: true });
    expect(opened).toEqual([{ to: "/contacts/K-000002", ctrlKey: true }]);
  });

  it("a click on the link itself opens the record once, not twice", () => {
    const { opened } = setup();
    fireEvent.click(document.querySelector("a.dg-row-link") as HTMLElement);
    expect(opened).toHaveLength(1);
  });

  it("the selection checkbox and the row menu keep their own clicks", () => {
    const { opened, onSelectionChange } = setup();
    fireEvent.click(screen.getByRole("checkbox", { name: "Sélectionner K-000002" }));
    expect(onSelectionChange).toHaveBeenCalled();
    const selectCell = screen.getByRole("checkbox", { name: "Sélectionner K-000002" }).closest('[role="cell"]') as HTMLElement;
    fireEvent.click(selectCell);
    fireEvent.click(screen.getByRole("button", { name: FR_DATA_GRID_LABELS.rowActionsLabel }));
    expect(opened).toEqual([]);
  });
});
