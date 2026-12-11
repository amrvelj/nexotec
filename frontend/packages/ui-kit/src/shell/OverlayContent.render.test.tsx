// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { OverlayContent } from "./Overlay";

// KAN-948: a detail screen in an overlay layer touched the window's edge — the
// layer is bare. OverlayContent gives it the shell's page padding, the right
// side clear of the layer's close button (16 px in, 32 px wide).

describe("OverlayContent", () => {
  it("pads its screen like the shell's main area, clear of the close button", () => {
    render(
      <OverlayContent>
        <p>Detail</p>
      </OverlayContent>,
    );
    const frame = screen.getByText("Detail").parentElement as HTMLElement;
    // jsdom keeps a shorthand holding var() only as written.
    expect(frame.getAttribute("style")).toContain("padding: var(--sp-xl) 64px 60px var(--sp-xl)");
  });
});
