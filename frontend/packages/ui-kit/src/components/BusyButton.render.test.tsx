// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import { testTheme } from "../test/testTheme";
import { BusyButton } from "./BusyButton";

afterEach(cleanup);

// KAN-1655: a browser takes the focus off a button that becomes disabled, so this one never does while it saves.
describe("BusyButton", () => {
  const draw = (busy: boolean, onClick: () => void, onSubmit = () => {}) => (
    <MantineProvider theme={testTheme}>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          onSubmit();
        }}
      >
        <BusyButton type="submit" busy={busy} onClick={onClick}>
          Speichern
        </BusyButton>
      </form>
    </MantineProvider>
  );

  it("keeps the focus while it is busy, and neither a click nor Enter presses it", async () => {
    const user = userEvent.setup();
    const onClick = vi.fn();
    const onSubmit = vi.fn();
    const { rerender } = render(draw(false, onClick, onSubmit));
    const button = screen.getByRole("button", { name: "Speichern" });
    await user.click(button);
    expect(onClick).toHaveBeenCalledTimes(1);
    expect(onSubmit).toHaveBeenCalledTimes(1);

    rerender(draw(true, onClick, onSubmit));
    expect(screen.getByRole("button", { name: "Speichern" })).toBe(button);
    expect(button).toBeEnabled();
    expect(button).toHaveFocus();
    expect(button).toHaveAttribute("aria-disabled", "true");
    expect(button).toHaveAttribute("data-loading", "true");
    await user.click(button);
    await user.keyboard("{Enter}");
    expect(onClick).toHaveBeenCalledTimes(1);
    expect(onSubmit).toHaveBeenCalledTimes(1);

    rerender(draw(false, onClick, onSubmit));
    expect(button).not.toHaveAttribute("aria-disabled");
    await user.keyboard("{Enter}");
    expect(onClick).toHaveBeenCalledTimes(2);
  });
});
