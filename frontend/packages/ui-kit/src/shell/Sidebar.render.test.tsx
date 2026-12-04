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

function renderSidebar(overrides: Partial<SidebarProps> = {}) {
  const props: SidebarProps = {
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
  return render(
    <MantineProvider theme={testTheme}>
      <Sidebar {...props} />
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
    expect(admin.querySelector('[aria-hidden="true"]')).not.toBeNull(); // the hairline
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

  it("without an indicator the account button has no description and no marker", () => {
    const { container } = renderSidebar();
    expect(screen.getByRole("button", { name: "nav-account" })).not.toHaveAttribute("aria-describedby");
    expect(container.querySelector("[data-account-indicator]")).toBeNull();
  });
});
