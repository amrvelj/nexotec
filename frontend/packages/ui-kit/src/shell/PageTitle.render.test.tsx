// @vitest-environment jsdom
import type { ReactNode } from "react";
import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import { DetailHeader } from "../detail/DetailHeader";
import { testTheme } from "../test/testTheme";
import { typography } from "../tokens";
import { OverlayProvider, useOverlay } from "./Overlay";
import { PageTitle } from "./PageTitle";

// KAN-946 — one `h1` per screen, on a list and on a detail screen alike.

function show(ui: ReactNode) {
  return render(
    <MantineProvider theme={testTheme} env="test">
      {ui}
    </MantineProvider>
  );
}

const header = (title: string) => (
  <DetailHeader entityMark="K" title={title} businessKey="K-000123" labels={{ moreActions: "Weitere Aktionen" }} />
);

describe("PageTitle (KAN-946)", () => {
  it("is the page's h1, in the specification's type", () => {
    show(<PageTitle>Lagerbestand</PageTitle>);
    const title = screen.getByRole("heading", { level: 1, name: "Lagerbestand" });
    expect(title).toHaveStyle({ fontSize: "22px", fontWeight: "700", letterSpacing: typography.pageTitle.letterSpacing });
  });

  it("a detail screen's header names the record as the h1, its number beside it", () => {
    show(header("Muster AG"));
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(/^Muster AG$/);
    expect(screen.getByText("K-000123")).toBeInTheDocument();
  });

  it("a record opened over a screen is an h2: the screen under it stays the page", async () => {
    function Page() {
      const overlay = useOverlay();
      return (
        <>
          <PageTitle>Offerte</PageTitle>
          <button onClick={() => overlay.push({ key: "contact", content: header("Muster AG") })}>Kontakt</button>
        </>
      );
    }
    show(
      <OverlayProvider closeLabel="Schliessen">
        <Page />
      </OverlayProvider>
    );
    await userEvent.click(screen.getByRole("button", { name: "Kontakt" }));
    expect(await screen.findByRole("heading", { level: 2, name: "Muster AG" })).toBeInTheDocument();
    expect(document.querySelectorAll("h1")).toHaveLength(1);
  });
});
