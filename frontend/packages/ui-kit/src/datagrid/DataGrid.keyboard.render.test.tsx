// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { useState } from "react";
import { MantineProvider, Modal } from "@mantine/core";
import { testTheme } from "../test/testTheme";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { DataGrid, type DataGridProps } from "./DataGrid";
import type { GridColumnDef } from "./types";
import { FR_DATA_GRID_LABELS } from "../test/frenchLabels";

// jsdom has no layout: render every row (as DataGrid.rowActivate's test does).
// `rendered.from` stands in for scrolling: rows before it are outside the window.
const rendered = vi.hoisted(() => ({ from: 0 }));
vi.mock("@tanstack/react-virtual", () => ({
  useVirtualizer: ({ count, estimateSize }: { count: number; estimateSize: () => number }) => {
    const size = estimateSize();
    return {
      getVirtualItems: () =>
        Array.from({ length: count }, (_, index) => ({ index, key: index, start: index * size, size })).filter((item) => item.index >= rendered.from),
      getTotalSize: () => count * size,
      measure: () => {},
    };
  },
}));

// KAN-1101 (UI/UX Specification § Keyboard): ↑ ↓ move the row focus, Enter
// opens, ⌘↵ opens in a new tab, Space toggles the selection (it used to open
// the row), Esc clears a selection.

interface Row {
  id: string;
  name: string;
}
const ROWS: Row[] = [
  { id: "a", name: "Alfa" },
  { id: "b", name: "Bravo" },
  { id: "c", name: "Charlie" },
];
const columns: GridColumnDef<Row>[] = [{ id: "name", header: "Name", cell: ({ row }) => row.original.name }];

function Grid(props: Partial<DataGridProps<Row>> & { initiallySelected?: string[] }) {
  const [selected, setSelected] = useState<Set<string>>(new Set(props.initiallySelected ?? []));
  return (
    <DataGrid<Row>
      columns={columns}
      rows={ROWS}
      getRowId={(r) => r.id}
      sort={[]}
      onSortChange={() => {}}
      density="default"
      loading={false}
      fetchingNextPage={false}
      hasNextPage={false}
      onLoadMore={() => {}}
      total={3}
      totalIsEstimate={false}
      isFiltered={false}
      labels={FR_DATA_GRID_LABELS}
      emptyState={{ icon: null, title: "", description: "" }}
      selection={{
        selectedIds: selected,
        onSelectionChange: setSelected,
        selectAllLabel: "Tout",
        selectRowLabel: (r) => `Choisir ${r.name}`,
      }}
      {...props}
    />
  );
}

const rows = () => screen.getAllByRole("row").filter((r) => r.classList.contains("dg-row"));
const checkbox = (name: string) => screen.getByRole("checkbox", { name: `Choisir ${name}` }) as HTMLInputElement;

describe("DataGrid § Keyboard", () => {
  afterEach(() => {
    rendered.from = 0;
  });

  it("puts one row in the tab order and moves the focus with ↓ and ↑, stopping at the ends", async () => {
    const user = userEvent.setup();
    render(<Grid rowHref={(r) => `/x/${r.id}`} />);
    expect(rows().map((r) => r.tabIndex)).toEqual([0, -1, -1]);
    rows()[0].focus();
    await user.keyboard("{ArrowDown}");
    expect(document.activeElement).toBe(rows()[1]);
    await user.keyboard("{ArrowDown}{ArrowDown}");
    expect(document.activeElement).toBe(rows()[2]);
    await user.keyboard("{ArrowUp}");
    expect(document.activeElement).toBe(rows()[1]);
    expect(rows().map((r) => r.tabIndex)).toEqual([-1, 0, -1]);
  });

  it("Space toggles the focused row's selection and never opens it", async () => {
    const user = userEvent.setup();
    const onRowActivate = vi.fn();
    render(<Grid onRowActivate={onRowActivate} />);
    rows()[1].focus();
    await user.keyboard(" ");
    expect(checkbox("Bravo").checked).toBe(true);
    expect(onRowActivate).not.toHaveBeenCalled();
    await user.keyboard(" ");
    expect(checkbox("Bravo").checked).toBe(false);
    await user.keyboard("{Enter}");
    expect(onRowActivate).toHaveBeenCalledWith({ id: "b", name: "Bravo" });
  });

  it("Enter follows the row's link; ⌘↵ and Ctrl+↵ open it in a new tab", async () => {
    const user = userEvent.setup();
    const open = vi.spyOn(window, "open").mockReturnValue(null);
    const followed: string[] = [];
    render(
      <Grid
        rowHref={(r) => `/x/${r.id}`}
        linkComponent={({ to, ...rest }) => (
          <a
            {...rest}
            href={to}
            onClick={(event) => {
              event.preventDefault();
              followed.push(to);
            }}
          />
        )}
      />,
    );
    rows()[2].focus();
    await user.keyboard("{Enter}");
    expect(followed).toEqual(["/x/c"]);
    await user.keyboard("{Meta>}{Enter}{/Meta}");
    await user.keyboard("{Control>}{Enter}{/Control}");
    expect(open).toHaveBeenCalledTimes(2);
    expect(open).toHaveBeenCalledWith("/x/c", "_blank", "noopener");
    expect(followed).toEqual(["/x/c"]);
    open.mockRestore();
  });

  it("Esc on a row clears the selection and goes no further", async () => {
    const user = userEvent.setup();
    const outer = vi.fn();
    render(
      <div onKeyDown={(event) => event.key === "Escape" && outer()}>
        <Grid initiallySelected={["a", "c"]} />
      </div>,
    );
    rows()[0].focus();
    await user.keyboard("{Escape}");
    expect(checkbox("Alfa").checked).toBe(false);
    expect(checkbox("Charlie").checked).toBe(false);
    expect(outer).not.toHaveBeenCalled();
    await user.keyboard("{Escape}");
    expect(outer).toHaveBeenCalledTimes(1);
  });

  it("keeps a rendered row in the tab order when the focused one scrolls out of the window", async () => {
    const user = userEvent.setup();
    const { rerender } = render(<Grid rowHref={(r) => `/x/${r.id}`} />);
    rows()[0].focus();
    await user.keyboard("{ArrowDown}");
    expect(rows().map((r) => r.tabIndex)).toEqual([-1, 0, -1]);
    rendered.from = 2; // scrolled: only Charlie is rendered
    rerender(<Grid rowHref={(r) => `/x/${r.id}`} />);
    expect(rows().map((r) => r.tabIndex)).toEqual([0]);
  });

  it("inside a Mantine Modal, Esc on a row with a selection clears it and leaves the dialog open", async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    render(
      <MantineProvider theme={testTheme}>
        <Modal opened onClose={onClose} title="Dialog">
          <Grid initiallySelected={["a"]} />
        </Modal>
      </MantineProvider>,
    );
    // The modal's focus trap takes the focus once mounted; the user then moves to the row.
    await waitFor(() => expect(document.activeElement).not.toBe(document.body));
    rows()[0].focus();
    await user.keyboard("{Escape}");
    expect(checkbox("Alfa").checked).toBe(false);
    expect(onClose).not.toHaveBeenCalled();
    await user.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("Esc from the row's own checkbox clears the selection too, and inside a Mantine Modal leaves the dialog open", async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    render(
      <MantineProvider theme={testTheme}>
        <Modal opened onClose={onClose} title="Dialog">
          <Grid initiallySelected={["a", "b"]} />
        </Modal>
      </MantineProvider>,
    );
    await waitFor(() => expect(document.activeElement).not.toBe(document.body));
    checkbox("Bravo").focus();
    await user.keyboard("{Escape}");
    expect(checkbox("Alfa").checked).toBe(false);
    expect(checkbox("Bravo").checked).toBe(false);
    expect(onClose).not.toHaveBeenCalled();
    await user.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("Esc in the row's open ⋯ menu closes the menu and keeps the selection", async () => {
    const user = userEvent.setup();
    render(
      <MantineProvider theme={testTheme}>
        <Grid
          initiallySelected={["a"]}
          rowActions={() => ({ edit: [{ label: "Bearbeiten", icon: null, onClick: () => {} }] })}
        />
      </MantineProvider>,
    );
    await user.click(screen.getAllByRole("button", { name: FR_DATA_GRID_LABELS.rowActionsLabel })[1]);
    const item = await screen.findByRole("menuitem", { name: "Bearbeiten" });
    item.focus();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("menuitem", { name: "Bearbeiten" })).toBeNull());
    expect(checkbox("Alfa").checked).toBe(true);
  });

  it("a key in a cell's own control stays that control's", async () => {
    const user = userEvent.setup();
    render(<Grid />);
    checkbox("Alfa").focus();
    await user.keyboard("{ArrowDown}");
    expect(document.activeElement).toBe(checkbox("Alfa"));
  });
});
