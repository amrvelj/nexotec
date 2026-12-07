import type { ComponentType, CSSProperties, ReactNode } from "react";
import { tabRowStyle, tabStyle } from "../detail/tabStyles";

/** What the tab bar needs of a router's link: react-router's `Link` fits. */
export type TabLinkLike = ComponentType<{
  to: string;
  children?: ReactNode;
  style?: CSSProperties;
  "aria-current"?: "page";
}>;

const DefaultLink: TabLinkLike = ({ to, children, style, "aria-current": ariaCurrent }) => (
  <a href={to} style={style} aria-current={ariaCurrent}>
    {children}
  </a>
);

export interface LinkTab {
  /** The page the tab opens — its own address, so a link can name the tab. */
  href: string;
  label: string;
}

export interface LinkTabsProps {
  tabs: LinkTab[];
  /** The `href` of the tab whose page is shown. */
  activeHref: string;
  /** The landmark's name («Werkstatt»). Required: the kit ships no string. */
  label: string;
  /** The host app's router link; a plain `<a>` without one. */
  linkComponent?: TabLinkLike;
}

/**
 * A page's tab bar whose tabs are pages of their own (ADR-266): a `<nav>` of
 * links, the shown one marked `aria-current="page"`. It looks like
 * `DetailTabs` (one style, `detail/tabStyles`) and differs in what it is — a
 * link opens in a new tab, is copied, is reached by the browser's history;
 * `DetailTabs` stays the bar that switches a panel inside one page
 * (`role="tablist"`). The kit knows no router: the host passes its link.
 */
export function LinkTabs({ tabs, activeHref, label, linkComponent }: LinkTabsProps) {
  const Link = linkComponent ?? DefaultLink;
  return (
    <nav aria-label={label} style={tabRowStyle}>
      {tabs.map((tab) => {
        const isActive = tab.href === activeHref;
        return (
          <Link
            key={tab.href}
            to={tab.href}
            aria-current={isActive ? "page" : undefined}
            style={{ ...tabStyle(isActive), textDecoration: "none" }}
          >
            {tab.label}
          </Link>
        );
      })}
    </nav>
  );
}
