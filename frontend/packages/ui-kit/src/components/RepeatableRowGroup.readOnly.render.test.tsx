// @vitest-environment jsdom
import { describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import { RepeatableRowGroup, type RepeatableRowValue } from "./RepeatableRowGroup";
import { FR_REPEATABLE_ROW_LABELS as LABELS } from "../test/frenchLabels";
import { testTheme } from "../test/testTheme";

// KAN-1649 — a role that may not write the record sees every row's values and nothing to press but
// the former rows' toggle.

const ROWS: RepeatableRowValue[] = [
  { id: "r1", type: "mobile", value: "+41791110000", label: "Büro", isPrimary: true, consentGranted: true, consentScope: "service", consentSource: "phone" },
  { id: "r2", type: "mobile", value: "+41792220000", isPrimary: false, consentGranted: false },
  { id: "r3", type: "work", value: "+41443330000", isPrimary: true, consentGranted: false, doNotUse: true, doNotUseReason: "Falsche Nummer" },
];

function renderGroup(readOnly: boolean, rows = ROWS) {
  const write = vi.fn(async () => {});
  render(
    <MantineProvider theme={testTheme}>
      <RepeatableRowGroup
        mode="detail"
        readOnly={readOnly}
        label="Phones"
        valueLabel="Number"
        addLabel="Add phone"
        formerLabel="Former"
        typeOptions={[
          { value: "mobile", label: "Mobile" },
          { value: "work", label: "Work" },
        ]}
        defaultType="mobile"
        rows={rows}
        renderValueEditor={(value, onChange, _autoFocus, name) => <input aria-label={name} value={value} onChange={(e) => onChange(e.target.value)} />}
        onCreate={write}
        onUpdate={write}
        onDelete={write}
        consentScopeOptions={[
          { value: "marketing", label: "Marketing" },
          { value: "service", label: "Service" },
        ]}
        consentSourceOptions={[{ value: "phone", label: "By phone" }]}
        labels={LABELS}
      />
    </MantineProvider>,
  );
}

describe("RepeatableRowGroup, read-only (KAN-1649)", () => {
  it("shows the values on the same columns, with no input, star button, row menu or add button", async () => {
    renderGroup(true);

    for (const role of ["textbox", "combobox", "checkbox"]) expect(screen.queryAllByRole(role)).toEqual([]);
    expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual(["▸ Former (1)"]);

    const rows = Array.from(document.querySelectorAll<HTMLElement>("[data-row-read-only]"));
    expect(rows).toHaveLength(2);
    expect(within(rows[0]).getByText("Mobile")).toBeInTheDocument();
    expect(within(rows[0]).getByText("+41791110000")).toBeInTheDocument();
    expect(within(rows[0]).getByText("Büro")).toBeInTheDocument();
    expect(within(rows[0]).getByText(LABELS.yes)).toBeInTheDocument();
    expect(rows[0]).toHaveTextContent(`${LABELS.consentScope}: Service`);
    expect(rows[0]).toHaveTextContent(`${LABELS.consentSource}: By phone`);
    // Two of one type: which is the main one is still said, by a mark that is no button.
    expect(within(rows[0]).getByRole("img", { name: `${LABELS.primary} (Mobile)` })).toBeInTheDocument();
    expect(within(rows[1]).queryByRole("img")).toBeNull();
    expect(within(rows[1]).getByText(LABELS.no)).toBeInTheDocument();

    const header = document.querySelector<HTMLElement>('[data-row-part="header"]')!;
    expect(rows[0].querySelector("[data-column-template]")?.getAttribute("data-column-template")).toBe(header.dataset.columnTemplate);
  });

  it("still opens the former rows, which only read", async () => {
    const user = userEvent.setup();
    renderGroup(true);
    await user.click(screen.getByRole("button", { name: /Former/ }));
    expect(screen.getByText("+41443330000")).toBeInTheDocument();
    expect(screen.getByText("Falsche Nummer")).toBeInTheDocument();
  });

  it("says there is none, without the offer to add one", () => {
    renderGroup(true, []);
    expect(screen.getByText(LABELS.none)).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("is the editor as before without the flag", () => {
    renderGroup(false);
    expect(screen.getAllByRole("checkbox")).toHaveLength(2);
    expect(screen.getByRole("button", { name: "+ Add phone" })).toBeInTheDocument();
    expect(document.querySelector("[data-row-read-only]")).toBeNull();
  });
});
