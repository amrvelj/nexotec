// @vitest-environment jsdom
import { describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import { DataGrid } from "../datagrid/DataGrid";
import type { GridColumnDef } from "../datagrid/types";
import { RowMenu } from "./RowMenu";
import { FR_DATA_GRID_LABELS } from "../test/frenchLabels";
import { testTheme } from "../test/testTheme";

// jsdom has no layout — render every row (same mock as the other grid tests).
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

// KAN-252 — Mantine's Menu.Target opens the menu by cloning its child with
// an onClick and a ref. The default `⋯` trigger every grid row renders used
// to drop both, so no row menu ever opened.

const wrap = (ui: ReactNode) => render(<MantineProvider theme={testTheme}>{ui}</MantineProvider>);

interface Row {
  id: string;
  name: string;
}

const columns: GridColumnDef<Row>[] = [{ id: "name", header: "Name", cell: ({ row }) => row.original.name }];

describe("RowMenu default trigger", () => {
  it("opens on click and runs the picked action", async () => {
    const user = userEvent.setup();
    const onOpen = vi.fn();
    wrap(<RowMenu ariaLabel="Zeilenaktionen" groups={{ navigate: [{ label: "Öffnen", icon: null, onClick: onOpen }] }} />);

    await user.click(screen.getByRole("button", { name: "Zeilenaktionen" }));
    expect(await screen.findByRole("menu")).toBeInTheDocument();
    await user.click(screen.getByRole("menuitem", { name: "Öffnen" }));
    expect(onOpen).toHaveBeenCalledTimes(1);
  });

  it("opens from the keyboard", async () => {
    const user = userEvent.setup();
    wrap(<RowMenu ariaLabel="Zeilenaktionen" groups={{ edit: [{ label: "Bearbeiten", icon: null, onClick: () => {} }] }} />);

    screen.getByRole("button", { name: "Zeilenaktionen" }).focus();
    await user.keyboard("{Enter}");
    expect(await screen.findByRole("menu")).toBeInTheDocument();
  });

  const gridWithRowMenu = (onRowActivate: () => void, onEdit: () => void) => (
    <DataGrid<Row>
      columns={columns}
      rows={[{ id: "a", name: "Alfa" }]}
      getRowId={(r) => r.id}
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
      onRowActivate={onRowActivate}
      rowActions={() => ({ edit: [{ label: "Bearbeiten", icon: null, onClick: onEdit }] })}
      labels={{ ...FR_DATA_GRID_LABELS, rowActionsLabel: "Zeilenaktionen" }}
      emptyState={{ icon: null, title: "", description: "" }}
    />
  );

  it("opens a grid row's menu on click without activating the row", async () => {
    const user = userEvent.setup();
    const onRowActivate = vi.fn();
    const onEdit = vi.fn();
    wrap(gridWithRowMenu(onRowActivate, onEdit));

    await user.click(screen.getByRole("button", { name: "Zeilenaktionen" }));
    expect(await screen.findByRole("menu")).toBeInTheDocument();
    expect(onRowActivate).not.toHaveBeenCalled();

    await user.click(screen.getByRole("menuitem", { name: "Bearbeiten" }));
    expect(onEdit).toHaveBeenCalledTimes(1);
    expect(onRowActivate).not.toHaveBeenCalled();
  });

  it("opens a grid row's menu and runs an item on Enter, without activating the row", async () => {
    const user = userEvent.setup();
    const onRowActivate = vi.fn();
    const onEdit = vi.fn();
    wrap(gridWithRowMenu(onRowActivate, onEdit));

    screen.getByRole("button", { name: "Zeilenaktionen" }).focus();
    await user.keyboard("{Enter}");
    expect(await screen.findByRole("menu")).toBeInTheDocument();
    expect(onRowActivate).not.toHaveBeenCalled();

    screen.getByRole("menuitem", { name: "Bearbeiten" }).focus();
    await user.keyboard("{Enter}");
    expect(onEdit).toHaveBeenCalledTimes(1);
    expect(onRowActivate).not.toHaveBeenCalled();
  });
});

// § FR-UI-05 (KAN-947) — the standard skeleton's navigate group: the caller's «Öffnen», then
// «In neuem Tab öffnen» and «Link kopieren» for the row's own URL.
// KAN-1649 (ADR-104) — an action hidden for a role is left out of its group; with every group empty
// a header or row still showed a `⋯` that opened an empty menu.
describe("RowMenu without an entry", () => {
  it("draws no trigger, its own or the caller's", () => {
    wrap(
      <>
        <RowMenu ariaLabel="Zeilenaktionen" groups={{ navigate: [], edit: [], destructive: [] }} />
        <RowMenu ariaLabel="Weitere Aktionen" groups={{}} trigger={<button type="button">Weitere Aktionen</button>} />
      </>,
    );
    expect(screen.queryAllByRole("button")).toEqual([]);
  });
});

describe("RowMenu link items", () => {
  const linkLabels = { openInNewTab: "In neuem Tab öffnen", copyLink: "Link kopieren", linkCopied: "Link kopiert" };
  const groups = {
    navigate: [{ label: "Öffnen", icon: null, onClick: () => {} }],
    edit: [{ label: "Bearbeiten", icon: null, onClick: () => {} }],
  };
  const menuItemNames = () => screen.getAllByRole("menuitem").map((item) => item.textContent);

  it("are absent without an href", async () => {
    const user = userEvent.setup();
    wrap(<RowMenu ariaLabel="Zeilenaktionen" groups={groups} />);
    await user.click(screen.getByRole("button", { name: "Zeilenaktionen" }));
    await screen.findByRole("menu");
    expect(menuItemNames()).toEqual(["Öffnen", "Bearbeiten"]);
  });

  it("follow the caller's navigate items, before the next group", async () => {
    const user = userEvent.setup();
    wrap(<RowMenu ariaLabel="Zeilenaktionen" groups={groups} link={{ href: "/offers/42", labels: linkLabels }} />);
    await user.click(screen.getByRole("button", { name: "Zeilenaktionen" }));
    await screen.findByRole("menu");
    expect(menuItemNames()).toEqual(["Öffnen", "In neuem Tab öffnen", "Link kopieren", "Bearbeiten"]);
    // One divider, between the navigate group and the edit group.
    const menu = screen.getByRole("menu");
    const children = Array.from(menu.querySelectorAll('[role="menuitem"], .mantine-Menu-divider')).map((el) =>
      el.getAttribute("role") === "menuitem" ? el.textContent : "|"
    );
    expect(children).toEqual(["Öffnen", "In neuem Tab öffnen", "Link kopieren", "|", "Bearbeiten"]);
  });

  it("follow the caller's first navigate item («Öffnen»), before its other navigate items", async () => {
    const user = userEvent.setup();
    const navigate = [
      { label: "Öffnen", icon: null, onClick: () => {} },
      { label: "Kontakt öffnen", icon: null, onClick: () => {} },
      { label: "Präsentieren", icon: null, onClick: () => {} },
    ];
    wrap(<RowMenu ariaLabel="Zeilenaktionen" groups={{ ...groups, navigate }} link={{ href: "/offers/42", labels: linkLabels }} />);
    await user.click(screen.getByRole("button", { name: "Zeilenaktionen" }));
    await screen.findByRole("menu");
    expect(menuItemNames()).toEqual([
      "Öffnen",
      "In neuem Tab öffnen",
      "Link kopieren",
      "Kontakt öffnen",
      "Präsentieren",
      "Bearbeiten",
    ]);
  });

  it("form the navigate group on their own when the caller has none", async () => {
    const user = userEvent.setup();
    wrap(<RowMenu ariaLabel="Zeilenaktionen" groups={{ edit: groups.edit }} link={{ href: "/offers/42", labels: linkLabels }} />);
    await user.click(screen.getByRole("button", { name: "Zeilenaktionen" }));
    await screen.findByRole("menu");
    expect(menuItemNames()).toEqual(["In neuem Tab öffnen", "Link kopieren", "Bearbeiten"]);
  });

  it("«In neuem Tab öffnen» opens the href in a new tab, without an opener", async () => {
    const user = userEvent.setup();
    const open = vi.spyOn(window, "open").mockReturnValue(null);
    wrap(<RowMenu ariaLabel="Zeilenaktionen" groups={groups} link={{ href: "/offers/42", labels: linkLabels }} />);
    await user.click(screen.getByRole("button", { name: "Zeilenaktionen" }));
    await user.click(await screen.findByRole("menuitem", { name: "In neuem Tab öffnen" }));
    expect(open).toHaveBeenCalledWith("/offers/42", "_blank", "noopener");
    open.mockRestore();
  });

  it("«Link kopieren» puts the absolute URL on the clipboard, says so, then closes", async () => {
    const user = userEvent.setup();
    const writeText = vi.spyOn(navigator.clipboard, "writeText");
    wrap(<RowMenu ariaLabel="Zeilenaktionen" groups={groups} link={{ href: "/offers/42?tab=docs", labels: linkLabels }} />);
    await user.click(screen.getByRole("button", { name: "Zeilenaktionen" }));
    await user.click(await screen.findByRole("menuitem", { name: "Link kopieren" }));
    expect(writeText).toHaveBeenCalledWith(`${window.location.origin}/offers/42?tab=docs`);
    expect(window.location.origin).toMatch(/^https?:\/\//);
    expect(await navigator.clipboard.readText()).toBe(`${window.location.origin}/offers/42?tab=docs`);
    expect(await screen.findByRole("menuitem", { name: "Link kopiert" })).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("menu")).not.toBeInTheDocument(), { timeout: 3000 });
  });

  const grid = (withLabels: boolean) => (
    <DataGrid<Row>
      columns={columns}
      rows={[{ id: "a", name: "Alfa" }]}
      getRowId={(r) => r.id}
      sort={[]}
      onSortChange={() => {}}
      density="default"
      rowHref={(r) => `/rows/${r.id}`}
      loading={false}
      fetchingNextPage={false}
      hasNextPage={false}
      onLoadMore={() => {}}
      total={1}
      totalIsEstimate={false}
      isFiltered={false}
      rowActions={() => groups}
      rowMenuLinkLabels={withLabels ? linkLabels : undefined}
      labels={{ ...FR_DATA_GRID_LABELS, rowActionsLabel: "Zeilenaktionen" }}
      emptyState={{ icon: null, title: "", description: "" }}
    />
  );

  it("a grid with rowMenuLinkLabels gives every row menu its row's link", async () => {
    const user = userEvent.setup();
    const writeText = vi.spyOn(navigator.clipboard, "writeText");
    wrap(grid(true));
    await user.click(screen.getByRole("button", { name: "Zeilenaktionen" }));
    await screen.findByRole("menu");
    expect(menuItemNames()).toEqual(["Öffnen", "In neuem Tab öffnen", "Link kopieren", "Bearbeiten"]);
    await user.click(screen.getByRole("menuitem", { name: "Link kopieren" }));
    expect(writeText).toHaveBeenCalledWith(`${window.location.origin}/rows/a`);
  });

  it("a grid without them keeps its menu as it was", async () => {
    const user = userEvent.setup();
    wrap(grid(false));
    await user.click(screen.getByRole("button", { name: "Zeilenaktionen" }));
    await screen.findByRole("menu");
    expect(menuItemNames()).toEqual(["Öffnen", "Bearbeiten"]);
  });
});
