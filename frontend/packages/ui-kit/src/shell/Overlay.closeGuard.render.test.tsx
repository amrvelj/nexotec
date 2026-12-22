// @vitest-environment jsdom
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import { useEffect, useState } from "react";
import { testTheme } from "../test/testTheme";
import { OverlayProvider, useOverlay, useOverlayCloseGuard } from "./Overlay";

// KAN-1286 — a layer's content may hold its close: the close button and Escape ask the guard
// first, and a guard answering false keeps the layer open (the content asks its own question).

function Guarded({ asked }: { asked: () => void }) {
  const [dirty, setDirty] = useState(false);
  useOverlayCloseGuard(
    dirty
      ? () => {
          asked();
          return false;
        }
      : null,
  );
  return (
    <button type="button" onClick={() => setDirty(true)}>
      Taper
    </button>
  );
}

function OpensOnMount({
  asked,
  onClose,
}: {
  asked: () => void;
  onClose: () => void;
}) {
  const overlay = useOverlay();
  useEffect(() => {
    overlay.push({ key: "layer", content: <Guarded asked={asked} />, onClose });
    // Push once, on mount.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return null;
}

function mount() {
  const asked = vi.fn();
  const onClose = vi.fn();
  render(
    <MantineProvider theme={testTheme}>
      <OverlayProvider closeLabel="Fermer">
        <OpensOnMount asked={asked} onClose={onClose} />
      </OverlayProvider>
    </MantineProvider>,
  );
  return { asked, onClose };
}

const layerOpen = () =>
  screen.queryByRole("button", { name: "Fermer" }) !== null;

describe("Overlay — a close guard (KAN-1286)", () => {
  it("without a guard, the close button closes at once", async () => {
    const user = userEvent.setup();
    const { asked, onClose } = mount();
    await user.click(await screen.findByRole("button", { name: "Fermer" }));
    expect(layerOpen()).toBe(false);
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(asked).not.toHaveBeenCalled();
  });

  it("a guard answering false holds the close button and Escape, and is asked each time", async () => {
    const user = userEvent.setup();
    const { asked, onClose } = mount();
    await user.click(await screen.findByRole("button", { name: "Taper" }));

    await user.click(screen.getByRole("button", { name: "Fermer" }));
    expect(asked).toHaveBeenCalledTimes(1);
    expect(layerOpen()).toBe(true);

    await user.click(screen.getByRole("button", { name: "Taper" }));
    await user.keyboard("{Escape}");
    expect(asked).toHaveBeenCalledTimes(2);
    expect(layerOpen()).toBe(true);
    expect(onClose).not.toHaveBeenCalled();
  });
});
