// @vitest-environment jsdom
import { MantineProvider } from "@mantine/core";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { FR_GLOBAL_SEARCH_LABELS } from "../test/frenchLabels";
import { testTheme } from "../test/testTheme";
import { GlobalSearch, type GlobalSearchProps, type GlobalSearchResultItem } from "./GlobalSearch";

// KAN-946 (FR-UI-08): with nothing typed the search shows the records opened last. Before, nobody could hand
// them over in time, and neither the arrows nor Enter reached them.

const MEIER: GlobalSearchResultItem = { id: "c1", identifier: "K-000123", label: "Meier Anna", href: "/contacts/c1" };
const GOLF: GlobalSearchResultItem = { id: "s1", identifier: "S-000004", label: "VW Golf", href: "/stock/s1" };

function renderSearch(props: Partial<GlobalSearchProps> = {}) {
  const onSelect = vi.fn();
  render(
    <MantineProvider theme={testTheme} env="test">
      <GlobalSearch
        onSearch={async () => [{ key: "x", label: "Treffer", items: [{ id: "x1", label: "Fund", href: "/x/1" }] }]}
        onSelect={onSelect}
        loadRecents={async () => [MEIER, GOLF]}
        {...FR_GLOBAL_SEARCH_LABELS}
        {...props}
      />
    </MantineProvider>,
  );
  return { onSelect, open: () => userEvent.keyboard("{Meta>}k{/Meta}") };
}

const chosen = () => screen.getAllByRole("option").find((row) => row.getAttribute("aria-selected") === "true");

describe("GlobalSearch: recently opened records (KAN-946)", () => {
  it("reads them anew on each opening, with skeleton rows until they are there", async () => {
    let answer: (items: GlobalSearchResultItem[]) => void = () => {};
    const loadRecents = vi.fn(() => new Promise<GlobalSearchResultItem[]>((resolve) => (answer = resolve)));
    const { open } = renderSearch({ loadRecents });
    expect(loadRecents).not.toHaveBeenCalled();

    await open();
    const dialog = await screen.findByRole("dialog");
    expect(dialog.querySelector('[aria-busy="true"]')).not.toBeNull();
    answer([MEIER]);
    expect(await screen.findByText("Récents")).toBeInTheDocument();
    expect(dialog.querySelector('[aria-busy="true"]')).toBeNull();

    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await open();
    await waitFor(() => expect(loadRecents).toHaveBeenCalledTimes(2));
  });

  it("the arrows move through them and Enter opens the marked one", async () => {
    const { onSelect, open } = renderSearch();
    await open();
    await screen.findByText("Meier Anna");
    expect(chosen()).toHaveTextContent("Meier Anna");
    await userEvent.keyboard("{ArrowDown}");
    expect(chosen()).toHaveTextContent("VW Golf");
    await userEvent.keyboard("{Enter}");
    expect(onSelect).toHaveBeenCalledWith(GOLF);
  });

  it("gives way to what is typed and comes back when the field is empty again", async () => {
    const { open } = renderSearch();
    await open();
    await screen.findByText("Meier Anna");
    await userEvent.keyboard("{ArrowDown}f");
    expect(screen.queryByText("Meier Anna")).toBeNull();
    expect(await screen.findByText("Fund", {}, { timeout: 2000 })).toBeInTheDocument();
    await userEvent.keyboard("{Backspace}");
    expect(await screen.findByText("Meier Anna")).toBeInTheDocument();
    expect(chosen()).toHaveTextContent("Meier Anna");
  });

  it.each([
    ["none", async () => []],
    ["a failed read", () => Promise.reject(new Error("offline"))],
  ])("%s: no heading and no error", async (_case, loadRecents) => {
    const { open } = renderSearch({ loadRecents });
    await open();
    const dialog = await screen.findByRole("dialog");
    await waitFor(() => expect(dialog.querySelector('[aria-busy="true"]')).toBeNull());
    expect(screen.queryByText("Récents")).toBeNull();
    expect(screen.queryByText(FR_GLOBAL_SEARCH_LABELS.errorLabel)).toBeNull();
  });
});
