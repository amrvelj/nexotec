// @vitest-environment jsdom
import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import { testTheme } from "../test/testTheme";
import { DiscardQuestion } from "./DiscardQuestion";

// KAN-1286 — the one question before typed entries are thrown away: the caller's words, «keep
// editing» focused first (the safe answer), Escape keeps.

function mount() {
  const onDiscard = vi.fn();
  const onKeep = vi.fn();
  render(
    <MantineProvider theme={testTheme}>
      <DiscardQuestion
        opened
        title="Abandonner les saisies ?"
        discardLabel="Abandonner"
        keepLabel="Continuer la saisie"
        onDiscard={onDiscard}
        onKeep={onKeep}
      />
    </MantineProvider>,
  );
  return { onDiscard, onKeep };
}

describe("DiscardQuestion (KAN-1286)", () => {
  it("shows the caller's words and focuses «keep» first", async () => {
    mount();
    expect(
      await screen.findByRole("dialog", { name: "Abandonner les saisies ?" }),
    ).toBeInTheDocument();
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Continuer la saisie" }),
      ).toHaveFocus(),
    );
  });

  it("each answer calls its own handler; Escape keeps", async () => {
    const user = userEvent.setup();
    const { onDiscard, onKeep } = mount();
    await user.click(await screen.findByRole("button", { name: "Abandonner" }));
    expect(onDiscard).toHaveBeenCalledTimes(1);
    await user.click(
      screen.getByRole("button", { name: "Continuer la saisie" }),
    );
    await user.keyboard("{Escape}");
    expect(onKeep).toHaveBeenCalledTimes(2);
    expect(onDiscard).toHaveBeenCalledTimes(1);
  });
});
