// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { MantineProvider } from "@mantine/core";
import { testTheme } from "../test/testTheme";
import { PresentationBoundary, PresentModeHidden, usePresentMode } from "./PresentMode";

// KAN-1265 PR 14b: «Kundenansicht» in the page is the present mode's boundary without its layer —
// what a component hides while presenting it hides here too, and nothing else changes.

function Probe() {
  return <span data-testid="probe">{usePresentMode() ? "presenting" : "working"}</span>;
}

function mount(inside: boolean) {
  const content = (
    <>
      <Probe />
      <PresentModeHidden>
        <span>Kostenbasis CHF 20'444.44</span>
      </PresentModeHidden>
    </>
  );
  render(<MantineProvider theme={testTheme}>{inside ? <PresentationBoundary>{content}</PresentationBoundary> : content}</MantineProvider>);
}

describe("PresentationBoundary", () => {
  it("is the presentation boundary in the page: the internal content is not rendered, and no layer opens", () => {
    mount(true);
    expect(screen.getByTestId("probe")).toHaveTextContent("presenting");
    expect(screen.queryByText(/Kostenbasis/)).toBeNull();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("outside it, the page is the working page", () => {
    mount(false);
    expect(screen.getByTestId("probe")).toHaveTextContent("working");
    expect(screen.getByText(/Kostenbasis/)).toBeInTheDocument();
  });
});
