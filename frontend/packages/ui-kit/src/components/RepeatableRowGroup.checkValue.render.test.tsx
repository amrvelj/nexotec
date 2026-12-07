// @vitest-environment jsdom
import { useState } from "react";
import { describe, expect, it } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import { RepeatableRowGroup, type RepeatableRowValue } from "./RepeatableRowGroup";
import { FR_REPEATABLE_ROW_LABELS as LABELS } from "../test/frenchLabels";
import { testTheme } from "../test/testTheme";

// KAN-1046 — a saved row's value edited in place is judged by `checkValue` when its cell
// loses focus, the refusal said in that row (role=alert) through `describeError`; the edit is
// kept, and a corrected value clears the refusal. Without `checkValue` nothing is judged.

function Group({ checkValue }: { checkValue?: (value: string) => unknown }) {
  const [rows, setRows] = useState<RepeatableRowValue[]>([
    { id: "r1", type: "personal", value: "anna@example.ch", isPrimary: true, consentGranted: false, label: null },
  ]);
  return (
    <RepeatableRowGroup
      mode="create"
      label="E-mails"
      valueLabel="Address"
      addLabel="Add e-mail"
      formerLabel="Former"
      typeOptions={[{ value: "personal", label: "Personal" }]}
      defaultType="personal"
      rows={rows}
      renderValueEditor={(value, onChange, autoFocus, name) => (
        <input aria-label={autoFocus ? "New value" : name} value={value} onChange={(e) => onChange(e.target.value)} />
      )}
      onCreate={async () => {}}
      onUpdate={async (id, patch) => setRows((prev) => prev.map((r) => (r.id === id ? { ...r, ...patch } : r)))}
      onDelete={async () => {}}
      labels={LABELS}
      describeError={(err) => `refused: ${String(err)}`}
      checkValue={checkValue}
    />
  );
}

const noAt = (value: string) => (value.includes("@") ? null : "no-at");

function mount(checkValue?: (value: string) => unknown) {
  render(
    <MantineProvider theme={testTheme}>
      <Group checkValue={checkValue} />
    </MantineProvider>,
  );
  return screen.getByRole("textbox", { name: "Address" });
}

describe("RepeatableRowGroup checkValue (KAN-1046)", () => {
  it("refuses an edited saved row in its row on blur, keeps the edit, and clears once corrected", async () => {
    const user = userEvent.setup();
    const value = mount(noAt);

    await user.clear(value);
    await user.type(value, "keine-email");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument(); // judged on leaving, not per keystroke
    await user.tab();

    expect(await screen.findByRole("alert")).toHaveTextContent("refused: no-at");
    expect(value).toHaveValue("keine-email");

    await user.clear(value);
    await user.type(value, "anna@muster.ch");
    await user.tab();
    await waitFor(() => expect(screen.queryByRole("alert")).not.toBeInTheDocument());
  });

  it("judges nothing without checkValue", async () => {
    const user = userEvent.setup();
    const value = mount();
    await user.clear(value);
    await user.type(value, "keine-email");
    await user.tab();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});
