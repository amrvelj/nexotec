// @vitest-environment jsdom
import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import { Activity, Building2, Settings, ShieldCheck, Users } from "lucide-react";
import { useState } from "react";
import { Sidebar, type SidebarLabels, type SidebarProps } from "./Sidebar";
import type { NavGroupConfig, SidebarIndicator } from "./types";
import { testTheme } from "../test/testTheme";

// KAN-910 PR-1 (ADR-265): the kit's sidebar has had no render test of its own.
// It pins the collapsible group (heading button, closed entries out of the tab
// order, the sticky foot, the narrow flyout and its keyboard), the account
// menu's app entries and the indicator on the account cluster. Every string
// comes from the caller: the labels below are deliberately not German.

const LABELS: SidebarLabels = {
  mainNavigation: "nav-main",
  expandSidebar: "nav-expand",
  collapseSidebar: "nav-collapse",
  soon: "nav-soon",
  notifications: "nav-notifications",
  notificationsSoon: "nav-notifications-soon",
  accountMenu: "nav-account",
  language: "nav-language",
  switchDealership: "nav-switch",
  signOut: "nav-sign-out",
};

function groups(
  open: { admin: boolean; staff: boolean },
  onOpenChange: (id: string, open: boolean) => void = () => {},
): NavGroupConfig[] {
  return [
    { label: "group-master", items: [{ label: "item-contacts", href: "/contacts", icon: Users }] },
    {
      collapsible: true,
      id: "admin",
      label: "group-admin",
      icon: Settings,
      open: open.admin,
      onOpenChange: (next) => onOpenChange("admin", next),
      items: [
        { label: "item-business", href: "/administration/business", icon: Building2 },
        { label: "item-users", href: "/administration/users", icon: Users },
      ],
    },
    {
      collapsible: true,
      id: "staff",
      label: "group-staff",
      icon: ShieldCheck,
      open: open.staff,
      onOpenChange: (next) => onOpenChange("staff", next),
      items: [{ label: "item-platform-users", href: "/platform/users", icon: ShieldCheck }],
    },
  ];
}

function sidebarProps(overrides: Partial<SidebarProps> = {}): SidebarProps {
  return {
    brand: <span />,
    productName: "product",
    groups: groups({ admin: false, staff: false }),
    activeHref: "/contacts",
    collapsed: false,
    onToggleCollapsed: () => {},
    user: { name: "Test User", email: "user@example.ch", role: "role" },
    uiLanguage: "de",
    onLanguageChange: () => {},
    onSignOut: () => {},
    labels: LABELS,
    ...overrides,
  };
}

function renderSidebar(overrides: Partial<SidebarProps> = {}) {
  return render(
    <MantineProvider theme={testTheme}>
      <Sidebar {...sidebarProps(overrides)} />
    </MantineProvider>,
  );
}

/** The app's side: it owns whether a group is open. */
function Controlled({ collapsed = false, activeHref = "/contacts" }: { collapsed?: boolean; activeHref?: string }) {
  const [open, setOpen] = useState({ admin: false, staff: false });
  return (
    <MantineProvider theme={testTheme}>
      <Sidebar
        brand={<span />}
        productName="product"
        groups={groups(open, (id, next) => setOpen((previous) => ({ ...previous, [id]: next })))}
        activeHref={activeHref}
        collapsed={collapsed}
        onToggleCollapsed={() => {}}
        uiLanguage="de"
        onLanguageChange={() => {}}
        onSignOut={() => {}}
        labels={LABELS}
      />
    </MantineProvider>
  );
}

describe("Sidebar — a collapsible group, wide (KAN-910)", () => {
  it("is a heading button that says it is closed and keeps its entries out of reach", () => {
    renderSidebar();
    const heading = screen.getByRole("button", { name: "group-admin" });
    expect(heading.tagName).toBe("BUTTON");
    expect(heading).toHaveAttribute("aria-expanded", "false");
    const entries = document.getElementById(heading.getAttribute("aria-controls")!)!;
    expect(entries).not.toBeVisible();
    expect(screen.queryByRole("link", { name: "item-business" })).not.toBeInTheDocument();
  });

  it("reports the toggle to the app and shows the entries as links once the app opens it", async () => {
    const onOpenChange = vi.fn();
    const view = renderSidebar({ groups: groups({ admin: false, staff: false }, onOpenChange) });
    await userEvent.click(screen.getByRole("button", { name: "group-admin" }));
    expect(onOpenChange).toHaveBeenCalledWith("admin", true);

    view.rerender(
      <MantineProvider theme={testTheme}>
        <Sidebar
          brand={<span />}
          productName="product"
          groups={groups({ admin: true, staff: false }, onOpenChange)}
          activeHref="/contacts"
          collapsed={false}
          onToggleCollapsed={() => {}}
          uiLanguage="de"
          onLanguageChange={() => {}}
          onSignOut={() => {}}
          labels={LABELS}
        />
      </MantineProvider>,
    );
    const heading = screen.getByRole("button", { name: "group-admin" });
    expect(heading).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("link", { name: "item-business" })).toHaveAttribute("href", "/administration/business");
  });

  it("opens and closes from the keyboard alone", async () => {
    render(<Controlled />);
    const heading = screen.getByRole("button", { name: "group-admin" });
    heading.focus();
    await userEvent.keyboard("{Enter}");
    expect(heading).toHaveAttribute("aria-expanded", "true");
    await userEvent.tab();
    expect(screen.getByRole("link", { name: "item-business" })).toHaveFocus();
    heading.focus();
    await userEvent.keyboard(" ");
    expect(heading).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("link", { name: "item-business" })).not.toBeInTheDocument();
  });

  it("shows the active colour on the heading while the current page lies inside, open or closed", () => {
    renderSidebar({ activeHref: "/administration/users" });
    const inside = screen.getByRole("button", { name: "group-admin" });
    const outside = screen.getByRole("button", { name: "group-staff" });
    expect(inside.style.color).not.toBe(outside.style.color);
  });

  it("sticks every heading to the foot of the navigation area, stacked, with a hairline above the first", () => {
    const { container } = renderSidebar();
    const scroller = container.querySelector<HTMLElement>("[data-sidebar-scroll]")!;
    const admin = container.querySelector<HTMLElement>('[data-nav-group-heading="admin"]')!;
    const staff = container.querySelector<HTMLElement>('[data-nav-group-heading="staff"]')!;
    // A direct child of the scroll area: sticky only works inside its containing block.
    expect(admin.parentElement).toBe(scroller);
    expect(staff.parentElement).toBe(scroller);
    expect(scroller.style.overflowY).toBe("auto");
    expect(admin.style.position).toBe("sticky");
    expect(staff.style.position).toBe("sticky");
    expect(staff.style.bottom).toBe("0px");
    expect(admin.style.bottom).toBe("36px");
    // …and at the top once their entries are scrolled past: always findable.
    expect(admin.style.top).toBe("0px");
    expect(staff.style.top).toBe("49px"); // the admin heading (36) and its hairline (13) above it
    expect(admin.querySelector('[aria-hidden="true"]')).not.toBeNull(); // the hairline
  });
});

describe("Sidebar — opening a group scrolls its entries into view (KAN-910 criterion 4)", () => {
  // jsdom lays nothing out: the scroll area and the group's entries get the
  // offsets of a short sidebar whose «admin» entries lie below the fold, the
  // current entry its box 300–336 px into those entries (boxes, because a
  // link's own offset is measured from the scroll area, not from its group),
  // and every scrollTop the sidebar writes is recorded.
  function stubLayout() {
    const written: number[] = [];
    const measure = (el: HTMLElement, what: "top" | "height" | "client") => {
      if (el.hasAttribute("data-sidebar-scroll")) return what === "client" ? 300 : 0;
      if (el.id === "nav-group-admin") return what === "top" ? 400 : what === "height" ? 360 : 0;
      return 0;
    };
    const box = (top: number, bottom: number) => ({ top, bottom, left: 0, right: 0, x: 0, y: top, width: 0, height: bottom - top, toJSON: () => ({}) }) as DOMRect;
    const spies = [
      vi.spyOn(HTMLElement.prototype, "offsetTop", "get").mockImplementation(function (this: HTMLElement) {
        return measure(this, "top");
      }),
      vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockImplementation(function (this: HTMLElement) {
        return measure(this, "height");
      }),
      vi.spyOn(Element.prototype, "clientHeight", "get").mockImplementation(function (this: Element) {
        return measure(this as HTMLElement, "client");
      }),
      vi.spyOn(Element.prototype, "scrollTop", "set").mockImplementation((value: number) => {
        written.push(value);
      }),
      vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
        if (this.id === "nav-group-admin") return box(1000, 1360);
        if (this.getAttribute("aria-current") === "page") return box(1300, 1336);
        return box(0, 0);
      }),
    ];
    return { written, restore: () => spies.forEach((spy) => spy.mockRestore()) };
  }

  it("scrolls a group the user opens so its entries fill the room above the headings at the foot, its heading kept", async () => {
    const layout = stubLayout();
    try {
      render(<Controlled />);
      expect(layout.written).toEqual([]);
      await userEvent.click(screen.getByRole("button", { name: "group-admin" }));
      // Room: 300 − 36 (the staff heading stuck below) = 264. The entries end at
      // 760, so 496 would show their end — but the heading starts at 351
      // (400 − 36 − the 13 px hairline), and it stays in view.
      expect(layout.written).toEqual([351]);
    } finally {
      layout.restore();
    }
  });

  it("scrolls a group open at mount — the page lies inside it — to the current page's entry", () => {
    const layout = stubLayout();
    try {
      renderSidebar({ groups: groups({ admin: true, staff: false }), activeHref: "/administration/users" });
      // The current entry ends at 400 + 300 + 36 = 736; with 264 px of room the
      // sidebar scrolls to 472, the heading sticking at the top, so the entry is visible.
      expect(layout.written).toEqual([472]);
    } finally {
      layout.restore();
    }
  });
});

describe("Sidebar — collapsed, every icon link carries its name (KAN-946)", () => {
  it("names each entry's link by its label, which wide the visible text already does", () => {
    renderSidebar({ collapsed: true, groups: groups({ admin: false, staff: false }), activeHref: "/contacts" });
    const link = screen.getByRole("link", { name: "item-contacts" });
    expect(link).toHaveAttribute("href", "/contacts");
    expect(link).toHaveAttribute("aria-current", "page");
  });

  it("a «soon» entry, collapsed, is a disabled link that still carries its name", () => {
    renderSidebar({
      collapsed: true,
      groups: [{ label: "group-master", items: [{ label: "item-finance", href: "/finance", icon: Users, status: "soon" }] }],
      activeHref: "/contacts",
    });
    expect(screen.getByRole("link", { name: "item-finance" })).toHaveAttribute("aria-disabled", "true");
  });

  it("wide, the link adds no label of its own beside its text", () => {
    renderSidebar({ collapsed: false, groups: groups({ admin: false, staff: false }), activeHref: "/contacts" });
    expect(screen.getByRole("link", { name: "item-contacts" })).not.toHaveAttribute("aria-label");
  });
});

describe("Sidebar — a collapsible group, narrow (KAN-910)", () => {
  it("is exactly one icon, active while the current page lies inside", () => {
    renderSidebar({ collapsed: true, groups: groups({ admin: true, staff: false }), activeHref: "/administration/users" });
    const admin = screen.getByRole("button", { name: "group-admin" });
    expect(admin).toHaveAttribute("data-active", "true");
    expect(screen.getByRole("button", { name: "group-staff" })).not.toHaveAttribute("data-active");
    // Open or not, narrow shows no entry of the group in the bar itself.
    expect(screen.queryByRole("link", { name: "item-business" })).not.toBeInTheDocument();
  });

  it("opens a flyout headed by the group, moves with the arrow keys and gives focus back on Esc", async () => {
    render(<Controlled collapsed activeHref="/administration/users" />);
    const icon = screen.getByRole("button", { name: "group-admin" });
    icon.focus();
    await userEvent.keyboard("{Enter}");
    const flyout = await screen.findByRole("menu", { name: "group-admin" });
    expect(within(flyout).getByText("group-admin")).toBeInTheDocument();
    const business = within(flyout).getByRole("menuitem", { name: "item-business" });
    const users = within(flyout).getByRole("menuitem", { name: "item-users" });
    // Entries stay anchors: a middle click opens a tab.
    expect(business.tagName).toBe("A");
    expect(business).toHaveAttribute("href", "/administration/business");
    expect(users).toHaveAttribute("aria-current", "page");

    // Focus enters the flyout; the arrow keys walk its entries.
    await userEvent.keyboard("{ArrowDown}");
    await waitFor(() => expect(business).toHaveFocus());
    await userEvent.keyboard("{ArrowDown}");
    expect(users).toHaveFocus();
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("menu", { name: "group-admin" })).not.toBeInTheDocument());
    await waitFor(() => expect(icon).toHaveFocus());
  });

  it("opens the flyout with Space and a click as well", async () => {
    render(<Controlled collapsed />);
    const icon = screen.getByRole("button", { name: "group-staff" });
    icon.focus();
    await userEvent.keyboard(" ");
    expect(await screen.findByRole("menuitem", { name: "item-platform-users" })).toBeInTheDocument();
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("menu")).not.toBeInTheDocument());
    await userEvent.click(icon);
    expect(await screen.findByRole("menuitem", { name: "item-platform-users" })).toBeInTheDocument();
  });
});

describe("Sidebar — an entry whose name says its group (KAN-910 criterion 17)", () => {
  // «Verkauf» is an entry of «Module» and of «Verwaltung»: read alone, the two links sound alike.
  const named = (open: boolean): NavGroupConfig[] => [
    { label: "group-modules", items: [{ label: "item-sales", href: "/sales", icon: Users }] },
    {
      collapsible: true,
      id: "admin",
      label: "group-admin",
      icon: Settings,
      open,
      onOpenChange: () => {},
      items: [{ label: "item-sales", accessibleName: "group-admin: item-sales", href: "/administration/sales", icon: Building2 }],
    },
  ];

  it("wide: shows the label, and names the link in full", () => {
    renderSidebar({ groups: named(true) });
    const entry = screen.getByRole("link", { name: "group-admin: item-sales" });
    expect(entry).toHaveAttribute("href", "/administration/sales");
    expect(entry).toHaveTextContent(/^item-sales$/);
    expect(screen.getByRole("link", { name: "item-sales" })).toHaveAttribute("href", "/sales");
  });

  it("narrow: the flyout's entry carries the same name", async () => {
    renderSidebar({ collapsed: true, groups: named(false) });
    await userEvent.click(screen.getByRole("button", { name: "group-admin" }));
    const entry = await screen.findByRole("menuitem", { name: "group-admin: item-sales" });
    expect(entry).toHaveTextContent(/^item-sales$/);
  });
});

describe("Sidebar — the account cluster (KAN-910)", () => {
  const indicator: SidebarIndicator = { tone: "warning", count: 2, label: "status-attention-2" };

  it("lists the app's entries as links between the switcher and sign-out", async () => {
    renderSidebar({
      accountEntries: [
        { label: "entry-account", href: "/account/profile", icon: ShieldCheck },
        { label: "entry-status", href: "/status", icon: Activity },
      ],
    });
    await userEvent.click(screen.getByRole("button", { name: "nav-account" }));
    const items = await screen.findAllByRole("menuitem");
    const names = items.map((item) => item.textContent);
    expect(names.indexOf("entry-account")).toBe(names.indexOf("entry-status") - 1);
    expect(names.indexOf("entry-status")).toBeLessThan(names.indexOf("nav-sign-out"));
    const status = screen.getByRole("menuitem", { name: "entry-status" });
    expect(status.tagName).toBe("A");
    expect(status).toHaveAttribute("href", "/status");
  });

  it("KAN-946: an action entry is a menu button that runs its callback, not a link", async () => {
    const onSelect = vi.fn();
    renderSidebar({
      accountEntries: [
        { label: "entry-account", href: "/account/profile", icon: ShieldCheck },
        { label: "entry-reset", onSelect, icon: Activity },
      ],
    });
    await userEvent.click(screen.getByRole("button", { name: "nav-account" }));
    const reset = await screen.findByRole("menuitem", { name: "entry-reset" });
    expect(reset.tagName).toBe("BUTTON");
    expect(reset).not.toHaveAttribute("href");
    const names = (await screen.findAllByRole("menuitem")).map((item) => item.textContent);
    expect(names.indexOf("entry-reset")).toBeLessThan(names.indexOf("nav-sign-out"));
    await userEvent.click(reset);
    expect(onSelect).toHaveBeenCalledTimes(1);
  });

  it("wide: dot and count at the right of the user card, its label the account button's description", () => {
    const { container } = renderSidebar({ accountIndicator: indicator });
    const account = screen.getByRole("button", { name: "nav-account" });
    expect(account).toHaveAccessibleDescription("status-attention-2");
    const marker = container.querySelector<HTMLElement>('[data-account-indicator="warning"]')!;
    expect(account.contains(marker)).toBe(true);
    expect(marker).toHaveTextContent("2");
  });

  it("narrow: a dot on the avatar", () => {
    const { container } = renderSidebar({ accountIndicator: indicator, collapsed: true });
    expect(screen.getByRole("button", { name: "nav-account" })).toHaveAccessibleDescription("status-attention-2");
    const dot = container.querySelector<HTMLElement>('[data-account-indicator="warning"]')!;
    expect(dot.style.position).toBe("absolute");
    expect(dot).toHaveTextContent("");
  });

  it("announces the indicator's label in a live region outside the button, there before the first one", () => {
    // The nav entry it replaced was a live region; the account card keeps that (KAN-910 PR-1 review).
    const view = renderSidebar();
    const region = view.container.querySelector<HTMLElement>("[data-account-indicator-live]")!;
    expect(region).toHaveAttribute("aria-live", "polite");
    expect(region).toHaveAttribute("aria-atomic", "true");
    expect(region).toHaveTextContent("");
    expect(screen.getByRole("button", { name: "nav-account" }).contains(region)).toBe(false);
    // Not a second role="status": the shell's notice slot is its one status strip (ADR-084).
    expect(screen.queryByRole("status")).toBeNull();
    view.rerender(<MantineProvider theme={testTheme}><Sidebar {...sidebarProps({ accountIndicator: indicator })} /></MantineProvider>);
    expect(view.container.querySelector("[data-account-indicator-live]")).toBe(region);
    expect(region).toHaveTextContent("status-attention-2");
  });

  it("without an indicator the account button has no description and no marker", () => {
    const { container } = renderSidebar();
    expect(screen.getByRole("button", { name: "nav-account" })).not.toHaveAttribute("aria-describedby");
    expect(container.querySelector("[data-account-indicator]")).toBeNull();
  });
});

// KAN-946 (§ i18n: no ellipsis on a label): the expanded sidebar cut long
// labels («Utilisateurs de la plateforme») with an ellipsis. A label wraps
// instead; its whole width is checked in a real browser by the layout lane
// (`apps/dms/e2e-layout/sidebarLabels.layout.ts`).
describe("Sidebar — a long label is never cut (KAN-946)", () => {
  it("wraps an entry's label rather than ending it in an ellipsis", () => {
    const { container } = renderSidebar();
    const labels = Array.from(container.querySelectorAll<HTMLElement>("[data-nav-label]"));
    expect(labels.length).toBeGreaterThan(0);
    for (const label of labels) {
      expect(label.style.textOverflow).not.toBe("ellipsis");
      expect(label.style.whiteSpace).toBe("normal");
    }
  });
});
