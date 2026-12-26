// @vitest-environment jsdom
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import { FilterEditor } from "./FilterEditor";
import type { FilterFieldDef, FilterPredicate } from "./filterPredicate";
import { FR_FILTER_EDITOR_LABELS } from "../test/frenchLabels";
import { testTheme } from "../test/testTheme";

// KAN-454 (ADR-076, KAN-168): a money filter's value is typed through the kit's ChfInput, never a
// bare number input; the predicate still stores a plain number, so the query parameter it becomes
// is unchanged. Held on the older FilterBuilder until it left the kit (KAN-1207), on the one filter
// editor since.

const PRICE: FilterFieldDef = { id: "basePrice", label: "Prix catalogue", type: "number", numberFormat: "chf", conditions: ["atLeast", "atMost"] };
const PS: FilterFieldDef = { id: "ps", label: "PS", type: "number", conditions: ["atLeast"] };

function open(field: FilterFieldDef) {
  const seen = vi.fn();
  function Host() {
    const [p, setP] = useState<FilterPredicate | undefined>(undefined);
    return (
      <FilterEditor
        field={field}
        predicate={p}
        onChange={(next) => {
          seen(next);
          setP(next ?? undefined);
        }}
        onClose={() => {}}
        labels={FR_FILTER_EDITOR_LABELS}
      />
    );
  }
  render(
    <MantineProvider theme={testTheme}>
      <Host />
    </MantineProvider>,
  );
  return () => seen.mock.calls.at(-1)?.[0] as FilterPredicate | null;
}

describe("FilterEditor — a CHF filter value (KAN-454)", () => {
  it("typing 40000 shows CHF 40'000.00 and stores 40000", async () => {
    const user = userEvent.setup();
    const last = open(PRICE);

    expect(screen.queryByRole("spinbutton")).not.toBeInTheDocument();
    const amount = screen.getByRole("textbox", { name: "au moins" });
    await user.type(amount, "40000");
    expect(amount).toHaveValue("CHF 40'000");
    await user.tab();
    expect(amount).toHaveValue("CHF 40'000.00");

    expect(last()).toMatchObject({ fieldId: "basePrice", type: "number", condition: "atLeast", value: 40000 });
    expect(typeof last()!.value).toBe("number");
  });

  it("keeps a partial amount while it is typed: CHF 0.50 can be entered", async () => {
    const user = userEvent.setup();
    const last = open(PRICE);

    const amount = screen.getByRole("textbox", { name: "au moins" });
    await user.type(amount, "0.");
    expect(amount).toHaveValue("CHF 0.");
    await user.type(amount, "5");
    expect(amount).toHaveValue("CHF 0.5");
    expect(last()!.value).toBe(0.5);
  });

  it("a number field without the CHF format keeps its plain number input", () => {
    const last = open(PS);
    const input = screen.getByLabelText("au moins");
    expect(input).not.toHaveValue("CHF");
    fireEvent.change(input, { target: { value: "150" } });
    expect(last()).toMatchObject({ condition: "atLeast", value: 150 });
    expect((input as HTMLInputElement).value).toBe("150");
  });
});
