// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import { SearchPicker, type SearchPickerColumn, type SearchPickerProps } from "./SearchPicker";
import { testTheme } from "../test/testTheme";

// KAN-1142 — one kit field for «type, pause, pick a hit from a short table», replacing the two
// local copies in D13 «Artikel» and the service catalogue's article row. It never fetches: the
// caller hands it the hits and says when a search has answered. Every string is the caller's.

afterEach(cleanup);

interface Hit {
  id: string;
  number: string;
  name: string;
  unit: string;
}

const HITS: Hit[] = [
  { id: "a1", number: "OL-5W30", name: "Huile moteur 5W-30", unit: "l" },
  { id: "a2", number: "WB-600", name: "Balai d'essuie-glace", unit: "pce" },
];

const COLUMNS: SearchPickerColumn<Hit>[] = [
  { key: "number", mono: true, render: (hit) => hit.number },
  { key: "name", render: (hit, picked) => (picked ? <strong>{hit.name}</strong> : hit.name) },
  { key: "unit", dimmed: true, render: (hit) => hit.unit },
];

function renderPicker(props: Partial<SearchPickerProps<Hit>> = {}) {
  const onPick = vi.fn();
  const onQueryChange = vi.fn();
  render(
    <MantineProvider theme={testTheme}>
      <SearchPicker<Hit>
        label="Article"
        placeholder="Numéro ou désignation"
        query=""
        onQueryChange={onQueryChange}
        hits={[]}
        hitKey={(hit) => hit.id}
        columns={COLUMNS}
        onPick={onPick}
        answered={false}
        emptyLabel="Aucun article actif trouvé."
        hitsTestId="hits"
        {...props}
      />
    </MantineProvider>,
  );
  return { onPick, onQueryChange };
}

/** Every visible text node and every accessible name in the document. */
function renderedStrings(): string[] {
  const texts: string[] = [];
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (node.parentElement?.closest("style, script")) continue;
    const text = node.textContent?.trim();
    if (text) texts.push(text);
  }
  document.body.querySelectorAll("[aria-label], [placeholder], [title]").forEach((el) => {
    texts.push(el.getAttribute("aria-label") ?? "", el.getAttribute("placeholder") ?? "", el.getAttribute("title") ?? "");
  });
  return texts.filter(Boolean);
}

describe("SearchPicker (KAN-1142)", () => {
  it("is a labelled field that hands each keystroke to the caller", async () => {
    const { onQueryChange } = renderPicker();
    const input = screen.getByRole("textbox", { name: (name) => name.startsWith("Article") });
    expect(input).toHaveAttribute("placeholder", "Numéro ou désignation");
    expect(input).toHaveAttribute("data-autofocus");
    await userEvent.type(input, "o");
    expect(onQueryChange).toHaveBeenCalledWith("o");
    expect(screen.queryByTestId("hits")).toBeNull();
  });

  it("says nothing before a search answered, and the caller's empty label once one found nothing", () => {
    renderPicker({ query: "xyz" });
    expect(screen.queryByText("Aucun article actif trouvé.")).toBeNull();
    cleanup();
    renderPicker({ query: "xyz", answered: true });
    expect(screen.getByText("Aucun article actif trouvé.")).toBeInTheDocument();
  });

  it("shows the hits as table rows in the caller's columns; a click picks the hit", async () => {
    const { onPick } = renderPicker({ query: "o", answered: true, hits: HITS });
    const table = screen.getByTestId("hits");
    const rows = within(table).getAllByRole("row");
    expect(rows).toHaveLength(2);
    expect(within(rows[0]).getAllByRole("cell").map((cell) => cell.textContent)).toEqual(["OL-5W30", "Huile moteur 5W-30", "l"]);
    // Without a picked key the rows claim no selection state at all.
    expect(rows[0]).not.toHaveAttribute("aria-selected");
    await userEvent.click(within(table).getByText("Balai d'essuie-glace"));
    expect(onPick).toHaveBeenCalledWith(HITS[1]);
    expect(screen.queryByText("Aucun article actif trouvé.")).toBeNull();
  });

  it("marks the picked hit when the caller keeps the table open after a pick", () => {
    renderPicker({ query: "o", answered: true, hits: HITS, pickedKey: "a2" });
    const rows = within(screen.getByTestId("hits")).getAllByRole("row");
    expect(rows[0]).toHaveAttribute("aria-selected", "false");
    expect(rows[1]).toHaveAttribute("aria-selected", "true");
    expect(within(rows[1]).getByText("Balai d'essuie-glace").tagName).toBe("STRONG");
  });

  it("shows the caller's error under the field", () => {
    renderPicker({ error: "La recherche a échoué." });
    expect(screen.getByText("La recherche a échoué.")).toBeInTheDocument();
  });

  it("ships no string of its own: everything rendered or announced is the caller's", () => {
    renderPicker({ query: "o", answered: true, hits: HITS, searching: true, required: true, error: "Il manque l'article." });
    const callers = new Set([
      "Article",
      "*",
      "Numéro ou désignation",
      "Il manque l'article.",
      ...HITS.flatMap((hit) => [hit.number, hit.name, hit.unit]),
    ]);
    expect(renderedStrings().filter((text) => !callers.has(text))).toEqual([]);
  });
});
