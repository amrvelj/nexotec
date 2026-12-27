// @vitest-environment jsdom
import type { ReactNode } from "react";
import { describe, expect, it } from "vitest";
import { render, screen, within } from "@testing-library/react";
import { MantineProvider } from "@mantine/core";
import { BackLink } from "./BackLink";
import { HintLine } from "./HintLine";
import type { LinkLike } from "./linkLike";
import { PageAnchors } from "./PageAnchors";
import { SectionCards } from "./SectionCards";
import { testTheme } from "../test/testTheme";

// KAN-910 (ADR-486): the parts of an overview page and of the pages it opens. Each links with the host's router link.

const mount = (ui: ReactNode) => render(<MantineProvider theme={testTheme}>{ui}</MantineProvider>);

const HostLink: LinkLike = ({ to, children, ...props }) => (
  <a href={`/app${to}`} data-host-link="" {...props}>
    {children}
  </a>
);

describe("SectionCards", () => {
  const CARDS = [
    { id: "a", href: "/a", icon: <svg />, name: "Firmendaten", line: "Firma, UID.", badge: <span>Offen</span> },
    { id: "b", href: "/b", icon: <svg />, name: "Sicherheit", line: "Zwei-Faktor-Pflicht." },
  ];

  it("is a named group under a second-level heading, each card one link named by its section and described by its line", () => {
    mount(<SectionCards heading="Betrieb" cards={CARDS} linkComponent={HostLink} />);
    const group = screen.getByRole("region", { name: "Betrieb" });
    expect(within(group).getByRole("heading", { level: 2, name: "Betrieb" })).toBeInTheDocument();
    const links = within(group).getAllByRole("link");
    expect(links.map((link) => link.getAttribute("href"))).toEqual(["/app/a", "/app/b"]);
    expect(links[0]).toHaveAccessibleName("Firmendaten");
    expect(links[0]).toHaveAccessibleDescription("Firma, UID.");
    expect(links[0]).toHaveTextContent("Offen");
  });

  it("the section to finish first stands wide, says how far it is and goes on by a button", () => {
    const next = { actionLabel: "Fortfahren", progress: { done: 3, total: 12, label: "3 von 12 erledigt" } };
    mount(<SectionCards heading="Betrieb" cards={[{ ...CARDS[1], next }, CARDS[0]]} linkComponent={HostLink} />);
    const card = screen.getByRole("group", { name: "Sicherheit" });
    expect(card.closest("li")).toHaveAttribute("data-wide");
    expect(card).toHaveAccessibleDescription("Zwei-Faktor-Pflicht.");
    expect(within(card).getByRole("progressbar", { name: "Sicherheit" })).toHaveAttribute("aria-valuetext", "3 von 12 erledigt");
    expect(within(card).getByRole("link", { name: "Fortfahren" })).toHaveAttribute("href", "/app/b");
    expect(screen.getByRole("link", { name: "Firmendaten" }).closest("li")).not.toHaveAttribute("data-wide");
  });

  it("a section without a count of its steps shows no bar", () => {
    mount(<SectionCards heading="Betrieb" cards={[{ ...CARDS[1], next: { actionLabel: "Fortfahren" } }]} />);
    expect(screen.queryByRole("progressbar")).toBeNull();
    expect(screen.getByRole("link", { name: "Fortfahren" })).toHaveAttribute("href", "/b");
  });
});

describe("PageAnchors", () => {
  it("is a named landmark of links to the page's sections, the one the address names marked", () => {
    const anchors = [
      { id: "identity", label: "Firma und UID", href: "?x=1#identity" },
      { id: "banking", label: "Bankkonten", href: "?x=1#banking" },
    ];
    mount(<PageAnchors label="Auf dieser Seite" anchors={anchors} activeId="banking" />);
    const links = within(screen.getByRole("navigation", { name: "Auf dieser Seite" })).getAllByRole("link");
    expect(links.map((link) => link.getAttribute("href"))).toEqual(["?x=1#identity", "?x=1#banking"]);
    expect(links.map((link) => link.getAttribute("aria-current"))).toEqual([null, "location"]);
  });
});

describe("BackLink and HintLine", () => {
  it("lead to the page above, and to the screen that sets what the line says", () => {
    mount(
      <>
        <BackLink href="/erweitert" linkComponent={HostLink}>
          Erweitert
        </BackLink>
        <HintLine href="/grundwerte" linkLabel="Grundwerte ändern" linkComponent={HostLink}>
          Raster im Planer: 15 Minuten
        </HintLine>
      </>,
    );
    expect(screen.getByRole("link", { name: "Erweitert" })).toHaveAttribute("href", "/app/erweitert");
    expect(screen.getByRole("link", { name: "Grundwerte ändern" })).toHaveAttribute("href", "/app/grundwerte");
    expect(screen.getByText("Raster im Planer: 15 Minuten")).toBeInTheDocument();
  });
});
