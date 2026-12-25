// @vitest-environment jsdom
import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import { InlineEditField } from "./InlineEditField";
import { testTheme } from "../test/testTheme";

// KAN-1113: an editable value at rest was a clickable <span> — no tab stop,
// no role, no key. A keyboard or screen-reader user could neither reach nor
// open it. Now it is a button named for the field it edits («Kilometerstand
// bearbeiten», the caller's translation), its value the description; Enter or
// Space opens it, and an edit ended with Enter or Esc gives the focus back.

function field(props: Partial<Omit<React.ComponentProps<typeof InlineEditField>, "onReload" | "reloadLabel">> = {}) {
  const onSave = props.onSave ?? vi.fn(async () => {});
  render(
    <MantineProvider theme={testTheme}>
      <button type="button">before</button>
      {/* A grid row opens its record on Enter: the value's key must stay the value's. */}
      <div role="row" data-testid="row" onKeyDown={props.disabled ? undefined : rowKey}>
        <InlineEditField
          value="12'500 km"
          editValue="12500"
          emptyLabel="Nicht angegeben"
          editLabel="Kilometerstand bearbeiten"
          describeError={() => "x"}
          {...props}
          onSave={onSave}
        />
      </div>
    </MantineProvider>,
  );
  return { onSave };
}
const rowKey = vi.fn();

describe("InlineEditField — opened by keyboard (KAN-1113)", () => {
  it("is reached with Tab, as a button named for its field, its value the description", async () => {
    field();
    const user = userEvent.setup();
    await user.tab();
    await user.tab();
    const value = screen.getByRole("button", { name: "Kilometerstand bearbeiten" });
    expect(value).toHaveFocus();
    expect(value).toHaveAccessibleDescription("12'500 km");
  });

  it("opens with Enter, and Esc gives the focus back to the value", async () => {
    rowKey.mockClear();
    field();
    const user = userEvent.setup();
    screen.getByRole("button", { name: "Kilometerstand bearbeiten" }).focus();
    await user.keyboard("{Enter}");
    const input = screen.getByRole("textbox");
    expect(input).toHaveValue("12500");
    expect(rowKey).not.toHaveBeenCalled();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.getByRole("button", { name: "Kilometerstand bearbeiten" })).toHaveFocus());
  });

  it("opens with Space, and a save with Enter gives the focus back to the value", async () => {
    const { onSave } = field();
    const user = userEvent.setup();
    screen.getByRole("button", { name: "Kilometerstand bearbeiten" }).focus();
    await user.keyboard(" ");
    const input = screen.getByRole("textbox");
    await user.clear(input);
    await user.type(input, "13000{Enter}");
    expect(onSave).toHaveBeenCalledWith("13000");
    await waitFor(() => expect(screen.getByRole("button", { name: "Kilometerstand bearbeiten" })).toHaveFocus());
  });

  it("saves the next edit after one ended with Esc: with Enter, and by moving away", async () => {
    const { onSave } = field();
    const user = userEvent.setup();
    const open = () => user.click(screen.getByRole("button", { name: "Kilometerstand bearbeiten" }));
    const type = async (text: string) => {
      await user.clear(screen.getByRole("textbox"));
      await user.type(screen.getByRole("textbox"), text);
    };
    await open();
    await type("1{Escape}");
    await open();
    await type("13000{Enter}");
    expect(vi.mocked(onSave).mock.calls).toEqual([["13000"]]);

    await open();
    await user.keyboard("{Escape}");
    await open();
    await type("14000");
    await user.click(screen.getByRole("button", { name: "before" }));
    expect(vi.mocked(onSave).mock.calls).toEqual([["13000"], ["14000"]]);
  });

  it("takes no focus and is no button when it cannot be edited", async () => {
    field({ disabled: true });
    expect(screen.queryByRole("button", { name: "Kilometerstand bearbeiten" })).toBeNull();
    const user = userEvent.setup();
    await user.tab();
    await user.tab();
    expect(document.body).toHaveFocus();
  });
});
