// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { useState } from "react";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import { FormDialog } from "./FormDialog";
import { SearchPicker, type SearchPickerColumn } from "./SearchPicker";
import { testTheme } from "../test/testTheme";

// KAN-1155 — a keyboard user picks a hit without the mouse: ↓/↑ move through the hits, Enter
// picks the active one and does not submit the surrounding FormDialog; ⌘↵ still does.

afterEach(cleanup);

interface Hit {
  id: string;
  number: string;
  name: string;
}

const HITS: Hit[] = [
  { id: "a1", number: "OL-5W30", name: "Huile moteur 5W-30" },
  { id: "a2", number: "WB-600", name: "Balai d'essuie-glace" },
  { id: "a3", number: "BR-11", name: "Plaquettes de frein" },
];

const COLUMNS: SearchPickerColumn<Hit>[] = [
  { key: "number", mono: true, render: (hit) => hit.number },
  { key: "name", render: (hit) => hit.name },
];

/** D13's shape: a FormDialog around a form whose one field is the picker. */
function renderInDialog(hits: Hit[] = HITS) {
  const onPick = vi.fn();
  const formSubmit = vi.fn();
  function Dialog() {
    const [query, setQuery] = useState("o");
    return (
      <FormDialog opened onClose={() => {}} title="Article" formId="f1" onSubmit={() => {}} submitLabel="OK" cancelLabel="Annuler">
        <form
          id="f1"
          onSubmit={(event) => {
            event.preventDefault();
            formSubmit();
          }}
        >
          <SearchPicker<Hit>
            label="Article"
            query={query}
            onQueryChange={setQuery}
            hits={hits}
            hitKey={(hit) => hit.id}
            columns={COLUMNS}
            onPick={onPick}
            answered
            emptyLabel="Aucun article."
            hitsTestId="hits"
          />
        </form>
      </FormDialog>
    );
  }
  render(
    <MantineProvider theme={testTheme}>
      <Dialog />
    </MantineProvider>,
  );
  const input = screen.getByRole("textbox", { name: (name) => name.startsWith("Article") });
  const rows = () => within(screen.getByTestId("hits")).getAllByRole("row");
  return { onPick, formSubmit, input, rows };
}

const activeRows = (rows: HTMLElement[]) => rows.filter((row) => row.hasAttribute("data-active"));

describe("SearchPicker keyboard (KAN-1155)", () => {
  it("moves through the hits with the arrow keys, naming the active one to assistive technology", async () => {
    const user = userEvent.setup();
    const { input, rows } = renderInDialog();
    await user.click(input);
    expect(activeRows(rows())).toEqual([]);
    expect(input).not.toHaveAttribute("aria-activedescendant");

    await user.keyboard("{ArrowDown}");
    expect(activeRows(rows())).toEqual([rows()[0]]);
    expect(input).toHaveAttribute("aria-activedescendant", rows()[0].id);
    // The field names the hit table it controls, so the active row is announced.
    expect(input).toHaveAttribute("aria-controls", screen.getByTestId("hits").id);

    await user.keyboard("{ArrowDown}{ArrowDown}{ArrowDown}");
    expect(activeRows(rows())).toEqual([rows()[2]]); // stops at the last hit
    await user.keyboard("{ArrowUp}");
    expect(activeRows(rows())).toEqual([rows()[1]]);
    expect(input).toHaveAttribute("aria-activedescendant", rows()[1].id);
  });

  it("picks the active hit with Enter and does not submit the dialog's form", async () => {
    const user = userEvent.setup();
    const { input, onPick, formSubmit } = renderInDialog();
    await user.click(input);
    await user.keyboard("{ArrowDown}{ArrowDown}{Enter}");
    expect(onPick).toHaveBeenCalledTimes(1);
    expect(onPick).toHaveBeenCalledWith(HITS[1]);
    expect(formSubmit).not.toHaveBeenCalled();
  });

  it("leaves Enter to the form while no hit is active, and ⌘↵ / Ctrl+↵ always submit", async () => {
    const user = userEvent.setup();
    const { input, onPick, formSubmit } = renderInDialog();
    await user.click(input);
    await user.keyboard("{Enter}");
    expect(onPick).not.toHaveBeenCalled();
    expect(formSubmit).toHaveBeenCalledTimes(1); // the field's own Enter, as before KAN-1155

    await user.keyboard("{ArrowDown}");
    await user.keyboard("{Meta>}{Enter}{/Meta}");
    expect(onPick).not.toHaveBeenCalled();
    expect(formSubmit).toHaveBeenCalledTimes(2);
    await user.keyboard("{Control>}{Enter}{/Control}");
    expect(onPick).not.toHaveBeenCalled();
    expect(formSubmit).toHaveBeenCalledTimes(3);
  });

  it("starts a new answer's hits with none active", async () => {
    const user = userEvent.setup();
    const onPick = vi.fn();
    const picker = (hits: Hit[]) => (
      <MantineProvider theme={testTheme}>
        <SearchPicker<Hit>
          label="Article"
          query="o"
          onQueryChange={() => {}}
          hits={hits}
          hitKey={(hit) => hit.id}
          columns={COLUMNS}
          onPick={onPick}
          answered
          emptyLabel="Aucun article."
          hitsTestId="hits"
        />
      </MantineProvider>
    );
    const { rerender } = render(picker(HITS));
    const input = screen.getByRole("textbox", { name: (name) => name.startsWith("Article") });
    await user.click(input);
    await user.keyboard("{ArrowDown}{ArrowDown}");
    const rows = () => within(screen.getByTestId("hits")).getAllByRole("row");
    expect(activeRows(rows())).toEqual([rows()[1]]);

    rerender(picker([HITS[2], HITS[0]])); // the next search answered
    expect(activeRows(rows())).toEqual([]);
    expect(input).not.toHaveAttribute("aria-activedescendant");
    await user.keyboard("{Enter}");
    expect(onPick).not.toHaveBeenCalled(); // never the hit that happened to sit at the old index
  });
});
