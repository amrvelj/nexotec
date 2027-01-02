// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import { RepeatableRowGroup } from "./RepeatableRowGroup";
import { FR_REPEATABLE_ROW_LABELS as LABELS } from "../test/frenchLabels";
import { testTheme } from "../test/testTheme";

// KAN-1919 (ADR-534): a row's refusals are the kit's one refusal line, `RefusalLine`, not a drawing of
// the group's own: a refused change of a row, a refused «does not work» and a refused new row.

const rows = [{ id: "r1", type: "mobile", value: "+41791110000", isPrimary: true, consentGranted: false }];

function renderGroup(refused: string) {
  const refuse = async () => {
    throw new Error("English for the log.");
  };
  render(
    <MantineProvider theme={testTheme}>
      <RepeatableRowGroup
        mode="detail"
        label="Phones"
        valueLabel="Number"
        addLabel="Add phone"
        formerLabel="Former"
        typeOptions={[{ value: "mobile", label: "Mobile" }]}
        defaultType="mobile"
        rows={rows}
        renderValueEditor={(value, onChange) => <input aria-label={`Value ${value}`} value={value} onChange={(e) => onChange(e.target.value)} />}
        onCreate={refuse}
        onUpdate={refuse}
        onDelete={refuse}
        describeError={() => refused}
        labels={LABELS}
      />
    </MantineProvider>,
  );
}

const refusalLine = async (text: string) => {
  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent(text);
  expect(alert).toHaveAttribute("data-field-refusal");
  return alert;
};

describe("RepeatableRowGroup's refusals (KAN-1919)", () => {
  it("says a refused change of a row with the kit's refusal line, under the row", async () => {
    const user = userEvent.setup();
    renderGroup("Nicht gespeichert.");
    await user.click(screen.getByRole("checkbox", { name: LABELS.consent }));
    const alert = await refusalLine("Nicht gespeichert.");
    expect(alert.closest('[data-row-part="row-error"]')).not.toBeNull();
  });

  it("says a refused «does not work» with the kit's refusal line", async () => {
    const user = userEvent.setup();
    renderGroup("Grund fehlt.");
    await user.click(screen.getByRole("button", { name: LABELS.rowActions("Phones") }));
    await user.click(await screen.findByRole("menuitem", { name: LABELS.doesNotWork }));
    await user.type(screen.getByPlaceholderText(LABELS.doesNotWorkReasonPlaceholder), "Kein Anschluss");
    const confirm = screen.getByPlaceholderText(LABELS.doesNotWorkReasonPlaceholder).parentElement!;
    await user.click(within(confirm).getAllByRole("button")[0]);
    await refusalLine("Grund fehlt.");
  });

  it("says a refused new row with the kit's refusal line", async () => {
    const user = userEvent.setup();
    renderGroup("Nummer unvollständig.");
    await user.click(screen.getByRole("button", { name: /Add phone/ }));
    await user.type(screen.getAllByRole("textbox").at(-1)!, "12");
    await user.click(screen.getByRole("button", { name: LABELS.save }));
    const alert = await refusalLine("Nummer unvollständig.");
    expect(alert.closest('[data-row-part="add-error"]')).not.toBeNull();
  });

  it("KAN-1920: Escape closes the add row and is claimed, so an overlay around the group stays", async () => {
    const user = userEvent.setup();
    const seen: boolean[] = [];
    const listener = (e: KeyboardEvent) => seen.push(e.defaultPrevented);
    window.addEventListener("keydown", listener);
    try {
      renderGroup("x");
      await user.click(screen.getByRole("button", { name: /Add phone/ }));
      await user.type(screen.getAllByRole("textbox").at(-1)!, "079");
      await user.keyboard("{Escape}");
      expect(screen.queryByRole("button", { name: LABELS.save })).toBeNull();
      expect(seen.at(-1)).toBe(true);
    } finally {
      window.removeEventListener("keydown", listener);
    }
  });
});
