// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import { InlineEditDisplay, InlineEditField } from "./InlineEditField";
import { testTheme } from "../test/testTheme";

// KAN-923 (Anto, 2026-12-08, option 1): an editable value always shows a
// small pencil, at rest — on staging the price and the address were edited
// by clicking an empty «Nicht gesetzt», the pencil appearing on hover only.
// An empty editable value shows its action («Preis erfassen») instead.

function field(props: Partial<Omit<React.ComponentProps<typeof InlineEditField>, "onReload" | "reloadLabel">> = {}) {
  return render(
    <MantineProvider theme={testTheme}>
      <InlineEditField value="CHF 24'900.00" editLabel="Wert bearbeiten" emptyLabel="Nicht angegeben" onSave={async () => {}} describeError={() => "x"} {...props} />
    </MantineProvider>,
  );
}

const pencilsIn = (container: HTMLElement) => container.querySelectorAll("[data-inline-edit-pencil]");

describe("InlineEditField shows that a value is editable without hover (KAN-923)", () => {
  it("draws the pencil at rest, before any pointer reaches the value", () => {
    const { container } = field();
    expect(screen.getByText("CHF 24'900.00")).toBeInTheDocument();
    expect(pencilsIn(container)).toHaveLength(1);
  });

  it("draws no pencil on a value that cannot be edited", () => {
    const { container } = field({ disabled: true });
    expect(pencilsIn(container)).toHaveLength(0);
  });

  it("shows the empty value's action instead of the empty label, and the action opens the editor", async () => {
    const { container } = field({ value: "", isEmpty: true, emptyAction: "Preis erfassen" });
    expect(screen.queryByText("Nicht angegeben")).not.toBeInTheDocument();
    const action = screen.getByText("Preis erfassen");
    expect(action).toHaveAttribute("data-inline-edit-action");
    expect(pencilsIn(container)).toHaveLength(1);
    await userEvent.setup().click(action);
    expect(screen.getByRole("textbox")).toBeInTheDocument();
  });

  it("keeps the empty label, italic, where no action is given — and still the pencil", () => {
    const { container } = field({ value: "", isEmpty: true });
    expect(screen.getByText("Nicht angegeben").style.fontStyle).toBe("italic");
    expect(pencilsIn(container)).toHaveLength(1);
  });

  it("shows the empty label, never the action, on an empty value that cannot be edited", () => {
    field({ value: "", isEmpty: true, emptyAction: "Preis erfassen", disabled: true });
    expect(screen.queryByText("Preis erfassen")).not.toBeInTheDocument();
    expect(screen.getByText("Nicht angegeben")).toBeInTheDocument();
  });
});

describe("InlineEditDisplay — the same look for an editor of the caller's own (KAN-923)", () => {
  it("draws the value with the pencil, its action when empty, and calls back on a click", async () => {
    let started = 0;
    const { container, rerender } = render(
      <InlineEditDisplay editLabel="Wert bearbeiten" emptyLabel="Nicht angegeben" emptyAction="Adresse erfassen" isEmpty onStartEdit={() => (started += 1)}>
        {""}
      </InlineEditDisplay>,
    );
    expect(pencilsIn(container)).toHaveLength(1);
    await userEvent.setup().click(screen.getByText("Adresse erfassen"));
    expect(started).toBe(1);

    rerender(
      <InlineEditDisplay editLabel="Wert bearbeiten" emptyLabel="Nicht angegeben" onStartEdit={() => (started += 1)}>
        Bahnhofstrasse 1, 8001 Zürich
      </InlineEditDisplay>,
    );
    expect(screen.getByText("Bahnhofstrasse 1, 8001 Zürich")).toBeInTheDocument();
    expect(pencilsIn(container)).toHaveLength(1);
  });
});
