// @vitest-environment jsdom
import type { CSSProperties, ReactNode } from "react";
import { describe, expect, it } from "vitest";
import { render, screen, within } from "@testing-library/react";
import { MantineProvider } from "@mantine/core";
import { LinkTabs } from "./LinkTabs";
import { DetailTabs } from "../detail/DetailTabs";
import { testTheme } from "../test/testTheme";

// KAN-963 (ADR-266) — a page's tab bar whose tabs are pages: links in a named
// landmark, the shown one `aria-current="page"`, never `role="tab"`.

const TABS = [
  { href: "/administration/workshop/labour-rates", label: "Stundenansätze" },
  { href: "/administration/workshop/article-groups", label: "Artikelgruppen" },
];

const mount = (ui: ReactNode) => render(<MantineProvider theme={testTheme}>{ui}</MantineProvider>);

describe("LinkTabs", () => {
  it("is a named landmark of links, the shown page marked", () => {
    mount(<LinkTabs tabs={TABS} activeHref={TABS[1].href} label="Werkstatt" />);
    const bar = screen.getByRole("navigation", { name: "Werkstatt" });
    const links = within(bar).getAllByRole("link");
    expect(links.map((link) => link.textContent)).toEqual(["Stundenansätze", "Artikelgruppen"]);
    expect(links.map((link) => link.getAttribute("href"))).toEqual(TABS.map((tab) => tab.href));
    expect(links[0]).not.toHaveAttribute("aria-current");
    expect(links[1]).toHaveAttribute("aria-current", "page");
    // Pages, not panels: nothing here claims to be a tab of a tablist.
    expect(screen.queryByRole("tablist")).toBeNull();
    expect(screen.queryByRole("tab")).toBeNull();
  });

  it("marks none when the address is no tab's", () => {
    mount(<LinkTabs tabs={TABS} activeHref="/administration/workshop" label="Werkstatt" />);
    for (const link of screen.getAllByRole("link")) expect(link).not.toHaveAttribute("aria-current");
  });

  it("renders the host's link, which gets the address, the mark and the look", () => {
    const seen: { to: string; current?: string; style?: CSSProperties }[] = [];
    const HostLink = ({
      to,
      children,
      style,
      "aria-current": current,
    }: {
      to: string;
      children?: ReactNode;
      style?: CSSProperties;
      "aria-current"?: "page";
    }) => {
      seen.push({ to, current, style });
      return (
        <a href={`#${to}`} data-host-link="" style={style} aria-current={current}>
          {children}
        </a>
      );
    };
    mount(<LinkTabs tabs={TABS} activeHref={TABS[0].href} label="Werkstatt" linkComponent={HostLink} />);
    expect(seen.map((link) => link.to)).toEqual(TABS.map((tab) => tab.href));
    expect(seen.map((link) => link.current)).toEqual(["page", undefined]);
    expect(screen.getAllByRole("link").every((link) => link.hasAttribute("data-host-link"))).toBe(true);
  });

  it("looks like DetailTabs: the same underline on the active tab, none on the others", () => {
    mount(
      <>
        <LinkTabs tabs={TABS} activeHref={TABS[0].href} label="Werkstatt" />
        <DetailTabs
          tabs={[
            { id: "a", label: "A" },
            { id: "b", label: "B" },
          ]}
          activeTab="a"
          onTabChange={() => {}}
        />
      </>,
    );
    const [activeLink, otherLink] = screen.getAllByRole("link");
    const [activeTab, otherTab] = screen.getAllByRole("tab");
    for (const property of ["borderBottom", "fontSize", "fontWeight", "color", "padding"] as const) {
      expect(activeLink.style[property]).toBe(activeTab.style[property]);
      expect(otherLink.style[property]).toBe(otherTab.style[property]);
    }
    expect(activeLink.style.borderBottom).not.toBe(otherLink.style.borderBottom);
  });
});
