import { useEffect, useId, useRef } from "react";
import type { AnchorHTMLAttributes, ComponentType, CSSProperties, ReactNode, Ref, RefObject } from "react";
import { Bell, Building2, Check, ChevronDown, ChevronRight, FileText, LogOut, PanelLeftClose, PanelLeftOpen } from "lucide-react";
import { Menu, SegmentedControl, Tooltip, UnstyledButton, VisuallyHidden } from "@mantine/core";
import { purple, radius, semantic, slate, spacing, white } from "../tokens";
import type {
  CollapsibleNavGroupConfig,
  NavGroupConfig,
  NavItemConfig,
  SidebarAccountEntry,
  SidebarIndicator,
} from "./types";

export const SIDEBAR_WIDTH_EXPANDED = 240;
export const SIDEBAR_WIDTH_COLLAPSED = 64;

export type UiLanguage = "de" | "fr" | "it" | "en";

/** The app's router link. Beyond `to`, it takes the anchor's own attributes
 * and a ref: the narrow flyout renders its menu items through it (KAN-910),
 * and Mantine's menu hands each item its keyboard handlers and ref.
 * React Router's `Link` fits as it is. */
type LinkLike = ComponentType<
  { to: string; children?: ReactNode; style?: CSSProperties; className?: string; ref?: Ref<HTMLAnchorElement> } & Omit<
    AnchorHTMLAttributes<HTMLAnchorElement>,
    "href" | "style" | "className" | "children"
  >
>;

const DefaultLink: LinkLike = ({ to, children, ...rest }) => (
  <a href={to} {...rest}>
    {children}
  </a>
);

/** Height of one collapsible group's heading row, its button (32 px) and the
 * row's padding: the sticky offsets stack in these steps. */
const GROUP_HEADING_ROW = 36;
/** The hairline above the first collapsible group, with its margins: part of
 * that group's sticky heading. */
const GROUP_HAIRLINE_ROW = 13;

export interface DealershipSummary {
  id: string;
  legalName: string;
}

/** Every user-visible string the sidebar renders (CLAUDE.md i18n: none is
 * hardcoded). Required, with no English default — a caller that forgets
 * one fails to type-check rather than shipping English chrome to a French
 * or Italian user (KAN-152). */
export interface SidebarLabels {
  /** aria-label of the `<nav>` landmark. */
  mainNavigation: string;
  expandSidebar: string;
  collapseSidebar: string;
  /** The badge on a not-yet-built nav module or the notifications row. */
  soon: string;
  notifications: string;
  /** The disabled notifications item in the collapsed account menu. */
  notificationsSoon: string;
  accountMenu: string;
  language: string;
  switchDealership: string;
  signOut: string;
}

/** The notifications row of the account cluster (KAN-216; D-A-40): the
 * bell, the unread count and what opening the inbox does. Without it the
 * row is the disabled Phase C placeholder. */
export interface SidebarNotifications {
  unreadCount: number;
  onOpen: () => void;
  /** The row's accessible name with the count in words, translated by the
   * caller ("Benachrichtigungen, 3 ungelesen"). */
  ariaLabel: string;
  /** Whether the inbox is the screen on show. */
  active?: boolean;
}

/** A page linked at the foot of the account menu (KAN-452: the public Terms
 * of Use and Privacy Policy). It opens in a new tab, so the screen the user
 * is working on is never lost. The label comes translated from the app. */
export interface SidebarFooterLink {
  label: string;
  href: string;
}

export interface SidebarProps {
  brand: ReactNode;
  productName: string;
  moduleSubtitle?: string;
  groups: NavGroupConfig[];
  activeHref: string;
  collapsed: boolean;
  onToggleCollapsed: () => void;
  /** `photoUrl` (KAN-401): the person's own photo, already loaded by the
   *  app (an object URL — the kit fetches nothing); the initial otherwise. */
  user?: { name: string; email: string; role?: string; photoUrl?: string | null };
  uiLanguage: UiLanguage;
  onLanguageChange: (language: UiLanguage) => void;
  onSignOut: () => void;
  /** The app's entries of the account menu, in order, between the dealership
   * switcher and sign-out (KAN-910: «Mein Konto», «Status»). Links. */
  accountEntries?: SidebarAccountEntry[];
  /** A state marker on the account cluster (KAN-910, moved from the «Status»
   * nav entry): dot and count at the right of the user card, a dot on the
   * avatar when collapsed; its label describes the account button. The app
   * decides who sees it. */
  accountIndicator?: SidebarIndicator;
  labels: SidebarLabels;
  /** The dealership the current session is acting as. */
  activeDealership?: DealershipSummary;
  /** Every dealership this user may switch to, normally including
   * activeDealership itself (WP-3 PR-3). The switcher renders only when it
   * offers a dealership other than the active one — the common case is a
   * single membership, where a permanent switcher control would be clutter
   * for no function. A session still acting in a dealership whose
   * membership was revoked (the list is read from the database, KAN-237)
   * keeps the switcher, the active one shown first as the current entry,
   * so the user can switch back without signing out. */
  memberships?: DealershipSummary[];
  onSwitchDealership?: (dealershipId: string) => void;
  /** The live notifications row (KAN-216); absent = the disabled placeholder. */
  notifications?: SidebarNotifications;
  /** Pages listed below a divider at the foot of the account menu, after
   * sign-out — the shell's footer (KAN-452). Omitted = no such entries. */
  footerLinks?: SidebarFooterLink[];
  /** Defaults to a plain `<a>`. Pass your router's Link (e.g. react-router's
   * `Link`, which already matches this `to`-prop shape) for SPA navigation. */
  linkComponent?: LinkLike;
}

/**
 * § Sidebar. "A collapsed sidebar never hides functionality" — every nav
 * item stays reachable, just icon-only with a tooltip. Width/transition/
 * colours all come from tokens, nothing hardcoded here.
 *
 * § Account cluster (revised 2026-08-16): sits directly above the collapse
 * toggle and is the ONLY place account chrome appears in the product — the
 * topbar carries the breadcrumb and nothing else. Three rows when expanded:
 * UI language, notifications (disabled until the app passes `notifications`,
 * KAN-216), and the user card opening
 * a menu (profile/preferences/dealership switcher/sign out). Collapsed:
 * avatar only, centred — clicking it opens the same menu with language and
 * notifications promoted into it as submenus/items, so nothing is
 * unreachable collapsed that was reachable expanded (WP-3 PR-3 adds the
 * dealership switcher on this same contract).
 *
 * § Collapsible groups (KAN-910, ADR-265): a group declared `collapsible` is a
 * heading button over its entries, open or closed as the app says; its
 * heading sticks to the foot of the navigation area while the entries above
 * it do not fit, so it is never scrolled out of reach. Collapsed, it is one
 * icon opening a flyout of its entries — still nothing unreachable.
 */
export function Sidebar({
  brand,
  productName,
  moduleSubtitle,
  groups,
  activeHref,
  collapsed,
  onToggleCollapsed,
  user,
  uiLanguage,
  onLanguageChange,
  onSignOut,
  accountEntries,
  accountIndicator,
  labels,
  activeDealership,
  memberships,
  onSwitchDealership,
  notifications,
  footerLinks,
  linkComponent,
}: SidebarProps) {
  const Link = linkComponent ?? DefaultLink;
  const scrollRef = useRef<HTMLDivElement>(null);
  const indicatorId = useId();
  const collapsibleGroups = groups.filter((group): group is CollapsibleNavGroupConfig => group.collapsible === true);
  const width = collapsed ? SIDEBAR_WIDTH_COLLAPSED : SIDEBAR_WIDTH_EXPANDED;
  const switchTargets = (memberships ?? []).filter((dealership) => dealership.id !== activeDealership?.id);
  const canSwitchDealership = Boolean(activeDealership && switchTargets.length > 0 && onSwitchDealership);
  const switcherEntries =
    activeDealership && !(memberships ?? []).some((dealership) => dealership.id === activeDealership.id)
      ? [activeDealership, ...switchTargets]
      : (memberships ?? []);

  return (
    <nav
      aria-label={labels.mainNavigation}
      style={{
        width,
        flexShrink: 0,
        height: "100vh",
        position: "sticky",
        top: 0,
        display: "flex",
        flexDirection: "column",
        backgroundColor: white,
        borderRight: `1px solid ${slate[2]}`,
        transition: "width 160ms ease",
        overflow: "hidden",
      }}
    >
      {/* Brand */}
      <div
        style={{
          height: 60,
          display: "flex",
          alignItems: "center",
          gap: spacing.sm,
          padding: collapsed ? 0 : `0 ${spacing.lg}`,
          justifyContent: collapsed ? "center" : "flex-start",
          borderBottom: `1px solid ${slate[2]}`,
          flexShrink: 0,
        }}
      >
        {brand}
        {!collapsed && (
          <div style={{ opacity: 1, transition: "opacity 60ms linear 100ms", overflow: "hidden" }}>
            <div style={{ fontSize: 14, fontWeight: 700, color: slate[9], whiteSpace: "nowrap" }}>
              {productName}
            </div>
            {moduleSubtitle && (
              <div style={{ fontSize: 11, color: slate[5], whiteSpace: "nowrap" }}>{moduleSubtitle}</div>
            )}
          </div>
        )}
      </div>

      {/* Nav groups */}
      <div
        ref={scrollRef}
        data-sidebar-scroll=""
        style={{ flex: 1, overflowY: "auto", position: "relative" }}
      >
        {/* The breathing room at either end is a block in the flow, not the scroll
            area's padding: a sticky heading's offsets count from inside the
            padding, and entries would show through below or above it. */}
        <div aria-hidden="true" style={{ height: spacing.sm }} />
        {groups.map((group, groupIndex) => {
          if (group.collapsible) {
            const collapsibleIndex = collapsibleGroups.indexOf(group);
            const props = {
              group,
              first: collapsibleIndex === 0,
              // Every collapsible heading below this one sits under it at the foot;
              // every one above it, over it at the top.
              stickyBottom: (collapsibleGroups.length - 1 - collapsibleIndex) * GROUP_HEADING_ROW,
              stickyTop: collapsibleIndex === 0 ? 0 : GROUP_HAIRLINE_ROW + collapsibleIndex * GROUP_HEADING_ROW,
              current: group.items.some((item) => item.href === activeHref),
              activeHref,
              soonLabel: labels.soon,
              Link,
            };
            return collapsed ? (
              <CollapsibleGroupIcon key={group.id} {...props} />
            ) : (
              <CollapsibleGroupWide key={group.id} {...props} scrollRef={scrollRef} />
            );
          }
          return (
            <div key={group.label ?? `group-${groupIndex}`} style={{ marginBottom: spacing.sm }}>
              {group.label ? (
                collapsed ? (
                  <div style={{ height: 1, backgroundColor: slate[2], margin: `${spacing.sm} ${spacing.md}` }} />
                ) : (
                  <div
                    style={{
                      fontSize: 11,
                      fontWeight: 700,
                      letterSpacing: "0.7px",
                      textTransform: "uppercase",
                      color: slate[4],
                      padding: `${spacing.xs} ${spacing.lg}`,
                    }}
                  >
                    {group.label}
                  </div>
                )
              ) : null}
              {group.items.map((item) => (
                <NavItem
                  key={item.href}
                  item={item}
                  collapsed={collapsed}
                  active={item.href === activeHref}
                  soonLabel={labels.soon}
                  Link={Link}
                />
              ))}
            </div>
          );
        })}
        <div aria-hidden="true" style={{ height: spacing.sm }} />
      </div>

      {/* Toggle + account cluster */}
      <div style={{ borderTop: `1px solid ${slate[2]}`, padding: spacing.sm, flexShrink: 0 }}>
        <button
          type="button"
          onClick={onToggleCollapsed}
          aria-label={collapsed ? labels.expandSidebar : labels.collapseSidebar}
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: collapsed ? "center" : "flex-start",
            gap: spacing.sm,
            width: "100%",
            padding: spacing.sm,
            border: "none",
            background: "none",
            borderRadius: radius.sm,
            color: slate[5],
            cursor: "pointer",
          }}
        >
          {collapsed ? <PanelLeftOpen size={18} strokeWidth={2} /> : <PanelLeftClose size={18} strokeWidth={2} />}
        </button>

        {!collapsed && (
          <div
            style={{
              marginTop: spacing.sm,
              paddingTop: spacing.sm,
              borderTop: `1px solid ${slate[2]}`,
              display: "flex",
              flexDirection: "column",
              gap: spacing.xs,
            }}
          >
            <SegmentedControl
              size="xs"
              fullWidth
              value={uiLanguage}
              onChange={(value) => onLanguageChange(value as UiLanguage)}
              data={[
                { label: "DE", value: "de" },
                { label: "FR", value: "fr" },
                { label: "IT", value: "it" },
                { label: "EN", value: "en" },
              ]}
            />
            {notifications ? (
              <UnstyledButton
                onClick={notifications.onOpen}
                aria-label={notifications.ariaLabel}
                aria-current={notifications.active ? "page" : undefined}
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: spacing.sm,
                  width: "100%",
                  padding: `7px ${spacing.sm}`,
                  borderRadius: radius.sm,
                  color: notifications.active ? purple[7] : slate[7],
                  backgroundColor: notifications.active ? purple[0] : undefined,
                  fontSize: 13,
                }}
              >
                <Bell size={16} strokeWidth={2} />
                <span>{labels.notifications}</span>
                {notifications.unreadCount > 0 && (
                  <span
                    aria-hidden="true"
                    style={{
                      marginLeft: "auto",
                      minWidth: 18,
                      textAlign: "center",
                      fontSize: 10,
                      fontWeight: 700,
                      color: white,
                      backgroundColor: purple[6],
                      borderRadius: radius.full,
                      padding: "1px 6px",
                    }}
                  >
                    {notifications.unreadCount > 99 ? "99+" : notifications.unreadCount}
                  </span>
                )}
              </UnstyledButton>
            ) : (
              /* Notifications: Phase C — visible so its place in the
                 cluster is settled, disabled until the app passes the live
                 row, same SOON convention as an unbuilt nav module. */
              <div
                aria-disabled="true"
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: spacing.sm,
                  width: "100%",
                  padding: `7px ${spacing.sm}`,
                  borderRadius: radius.sm,
                  color: slate[4],
                  fontSize: 13,
                  cursor: "default",
                }}
              >
                <Bell size={16} strokeWidth={2} />
                <span>{labels.notifications}</span>
                <span
                  style={{
                    marginLeft: "auto",
                    fontSize: 9,
                    fontWeight: 700,
                    letterSpacing: "0.5px",
                    border: `1px solid ${slate[2]}`,
                    borderRadius: radius.full,
                    padding: "1px 6px",
                  }}
                >
                  {labels.soon}
                </span>
              </div>
            )}
          </div>
        )}

        {user && (
          <Menu shadow="md" width={240} position="right-end" offset={8}>
            <Menu.Target>
              <UnstyledButton
                aria-label={labels.accountMenu}
                aria-describedby={accountIndicator ? indicatorId : undefined}
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: spacing.sm,
                  width: "100%",
                  justifyContent: collapsed ? "center" : "flex-start",
                  padding: spacing.xs,
                  marginTop: collapsed ? spacing.xs : 0,
                  borderRadius: radius.sm,
                }}
              >
                <div aria-hidden="true" style={{ position: "relative", flexShrink: 0, display: "flex" }}>
                  <div
                    style={{
                      width: 28,
                      height: 28,
                      borderRadius: "50%",
                      backgroundColor: purple[1],
                      color: purple[7],
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "center",
                      fontSize: 12,
                      fontWeight: 600,
                      overflow: "hidden",
                    }}
                  >
                    {user.photoUrl ? (
                      <img
                        src={user.photoUrl}
                        alt=""
                        data-testid="sidebar-account-photo"
                        style={{ width: "100%", height: "100%", objectFit: "cover" }}
                      />
                    ) : (
                      user.name.slice(0, 1).toUpperCase()
                    )}
                  </div>
                  {collapsed && accountIndicator && <IndicatorDot indicator={accountIndicator} floating />}
                </div>
                {!collapsed && (
                  <div style={{ overflow: "hidden", minWidth: 0 }}>
                    <div style={{ fontSize: 13, fontWeight: 600, color: slate[9], whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
                      {user.name}
                    </div>
                    {user.role && (
                      <div style={{ fontSize: 11, color: slate[5], whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{user.role}</div>
                    )}
                  </div>
                )}
                {!collapsed && accountIndicator && (
                  <span
                    aria-hidden="true"
                    data-account-indicator={accountIndicator.tone}
                    title={accountIndicator.label}
                    style={{
                      marginLeft: "auto",
                      display: "flex",
                      alignItems: "center",
                      gap: spacing.xs,
                      paddingRight: spacing.xs,
                      fontSize: 12,
                      fontWeight: 600,
                      color: semantic[accountIndicator.tone].text,
                      flexShrink: 0,
                    }}
                  >
                    <IndicatorDot indicator={accountIndicator} />
                    {accountIndicator.count ? (accountIndicator.count > 99 ? "99+" : accountIndicator.count) : null}
                  </span>
                )}
                {accountIndicator && (
                  <span id={indicatorId} hidden>
                    {accountIndicator.label}
                  </span>
                )}
              </UnstyledButton>
            </Menu.Target>
            <Menu.Dropdown>
              <Menu.Label>{user.email}</Menu.Label>

              {/* Collapsed sidebar promotes language + notifications into
                  this menu — nothing reachable expanded goes unreachable. */}
              {collapsed && (
                <>
                  <Menu.Divider />
                  <Menu.Label>{labels.language}</Menu.Label>
                  <div style={{ padding: `0 ${spacing.sm} ${spacing.xs}` }}>
                    <SegmentedControl
                      size="xs"
                      fullWidth
                      value={uiLanguage}
                      onChange={(value) => onLanguageChange(value as UiLanguage)}
                      data={[
                        { label: "DE", value: "de" },
                        { label: "FR", value: "fr" },
                        { label: "IT", value: "it" },
                        { label: "EN", value: "en" },
                      ]}
                    />
                  </div>
                  {notifications ? (
                    <Menu.Item
                      leftSection={<Bell size={16} />}
                      onClick={notifications.onOpen}
                      aria-label={notifications.ariaLabel}
                      rightSection={notifications.unreadCount > 0 ? notifications.unreadCount : null}
                    >
                      {labels.notifications}
                    </Menu.Item>
                  ) : (
                    <Menu.Item leftSection={<Bell size={16} />} disabled>
                      {labels.notificationsSoon}
                    </Menu.Item>
                  )}
                </>
              )}

              {canSwitchDealership && activeDealership && (
                <>
                  <Menu.Divider />
                  <Menu.Label>{labels.switchDealership}</Menu.Label>
                  {switcherEntries.map((dealership) => (
                    <Menu.Item
                      key={dealership.id}
                      leftSection={<Building2 size={16} />}
                      rightSection={dealership.id === activeDealership.id ? <Check size={14} /> : null}
                      disabled={dealership.id === activeDealership.id}
                      onClick={() => onSwitchDealership?.(dealership.id)}
                    >
                      {dealership.legalName}
                    </Menu.Item>
                  ))}
                </>
              )}

              <Menu.Divider />
              {(accountEntries ?? []).map((entry) => {
                const EntryIcon = entry.icon;
                const href = entry.href;
                if (href === undefined) {
                  return (
                    <Menu.Item key={entry.label} leftSection={<EntryIcon size={16} />} onClick={entry.onSelect}>
                      {entry.label}
                    </Menu.Item>
                  );
                }
                return (
                  <Menu.Item
                    key={href}
                    leftSection={<EntryIcon size={16} />}
                    renderRoot={(props) => <Link to={href} {...props} />}
                  >
                    {entry.label}
                  </Menu.Item>
                );
              })}
              <Menu.Item leftSection={<LogOut size={16} />} onClick={onSignOut}>
                {labels.signOut}
              </Menu.Item>
              {footerLinks && footerLinks.length > 0 && (
                <>
                  <Menu.Divider />
                  {footerLinks.map((link) => (
                    <Menu.Item
                      key={link.href}
                      component="a"
                      href={link.href}
                      target="_blank"
                      rel="noopener noreferrer"
                      leftSection={<FileText size={16} />}
                      fz="xs"
                      c="dimmed"
                    >
                      {link.label}
                    </Menu.Item>
                  ))}
                </>
              )}
            </Menu.Dropdown>
          </Menu>
        )}
        {user && (
          // The indicator's live region (KAN-910): the nav entry it replaced was
          // one. Always rendered, outside the button, so its first label and
          // every change of it are announced. aria-live rather than
          // role="status": the notice slot stays the shell's one status strip.
          <VisuallyHidden aria-live="polite" aria-atomic="true" data-account-indicator-live="">
            {accountIndicator?.label ?? ""}
          </VisuallyHidden>
        )}
      </div>
    </nav>
  );
}

function IndicatorDot({ indicator, floating = false }: { indicator: SidebarIndicator; floating?: boolean }) {
  return (
    <span
      aria-hidden="true"
      data-account-indicator={floating ? indicator.tone : undefined}
      style={{
        display: "block",
        width: 8,
        height: 8,
        borderRadius: radius.full,
        backgroundColor: semantic[indicator.tone].text,
        boxShadow: `0 0 0 2px ${white}`,
        ...(floating ? { position: "absolute", top: -2, right: -3 } : {}),
      }}
    />
  );
}

interface CollapsibleGroupProps {
  group: CollapsibleNavGroupConfig;
  /** The first collapsible group: a hairline sits above it. */
  first: boolean;
  /** Where the heading sticks, from the foot of the navigation area. */
  stickyBottom: number;
  /** Where the heading sticks, from the top of the navigation area, once the
   * entries are scrolled past it. */
  stickyTop: number;
  /** The current page lies inside the group. */
  current: boolean;
  activeHref: string;
  soonLabel: string;
  Link: LinkLike;
}

/** Wide: the heading, a full-width micro-label button with a chevron, sticky at
 * the foot of the scroll area and, once its entries are scrolled past it, at
 * the top; the entries below it, `hidden` while closed so
 * they are out of the tab order (§ Sidebar, KAN-910 criteria 3–5). */
function CollapsibleGroupWide({
  group,
  first,
  stickyBottom,
  stickyTop,
  current,
  activeHref,
  soonLabel,
  Link,
  scrollRef,
}: CollapsibleGroupProps & { scrollRef: RefObject<HTMLDivElement | null> }) {
  const itemsId = `nav-group-${group.id}`;
  const itemsRef = useRef<HTMLDivElement>(null);
  // Starts closed so that a group already open when the sidebar mounts — the
  // page lies inside it — is scrolled into view like one opened later.
  const wasOpen = useRef(false);

  // Opening a group scrolls its entries into view: as many as fit above the
  // headings that stay at the foot, not past the group's own heading — and
  // always as far as the current page's entry, when it lies further down (the
  // heading then sticks at the top). The entries' block is measured by its
  // offset in the scroll area, never by a stuck heading's box, which is not
  // where the heading sits in the flow; the entry, against that block.
  useEffect(() => {
    const opened = group.open && !wasOpen.current;
    wasOpen.current = group.open;
    const scroller = scrollRef.current;
    const items = itemsRef.current;
    if (!opened || !scroller || !items) return;
    const visibleEnd = scroller.clientHeight - stickyBottom;
    const entriesEnd = items.offsetTop + items.offsetHeight;
    const headingTop = items.offsetTop - GROUP_HEADING_ROW - (first ? GROUP_HAIRLINE_ROW : 0);
    let target = Math.min(entriesEnd - visibleEnd, headingTop - stickyTop);
    const currentEntry = items.querySelector<HTMLElement>('[aria-current="page"]');
    if (currentEntry) {
      const entryEnd = items.offsetTop + (currentEntry.getBoundingClientRect().bottom - items.getBoundingClientRect().top);
      target = Math.max(target, entryEnd - visibleEnd);
    }
    if (target > scroller.scrollTop) scroller.scrollTop = target;
  }, [group.open, scrollRef, stickyBottom, stickyTop, first]);

  const Chevron = group.open ? ChevronDown : ChevronRight;
  return (
    <>
      <div
        data-nav-group-heading={group.id}
        style={{
          position: "sticky",
          top: stickyTop,
          bottom: stickyBottom,
          zIndex: 1,
          backgroundColor: white,
          padding: "2px 0",
        }}
      >
        {first && <div aria-hidden="true" style={{ height: 1, backgroundColor: slate[2], margin: `4px 14px 8px` }} />}
        <UnstyledButton
          aria-expanded={group.open}
          aria-controls={itemsId}
          onClick={() => group.onOpenChange(!group.open)}
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            width: `calc(100% - 2 * ${spacing.sm})`,
            minHeight: 32,
            margin: `0 ${spacing.sm}`,
            padding: `4px 10px`,
            borderRadius: radius.sm,
            fontSize: 11,
            fontWeight: 700,
            letterSpacing: "0.7px",
            textTransform: "uppercase",
            textAlign: "left",
            // The active colour tells where the current page is, open or closed (criterion 2).
            color: current ? purple[7] : slate[5],
          }}
        >
          <span>{group.label}</span>
          <Chevron size={14} strokeWidth={2} aria-hidden="true" />
        </UnstyledButton>
      </div>
      <div id={itemsId} ref={itemsRef} hidden={!group.open} style={{ paddingTop: 2, marginBottom: spacing.sm }}>
        {group.items.map((item) => (
          <NavItem
            key={item.href}
            item={item}
            collapsed={false}
            active={item.href === activeHref}
            soonLabel={soonLabel}
            Link={Link}
          />
        ))}
      </div>
    </>
  );
}

/** Narrow: always exactly one icon, active while the current page is inside;
 * click, Enter or Space opens a flyout headed by the group's name whose
 * entries are links — arrow keys move, Esc closes and gives focus back to the
 * icon (KAN-910 criterion 6). */
function CollapsibleGroupIcon({ group, first, current, activeHref, soonLabel, Link }: CollapsibleGroupProps) {
  const Icon = group.icon;
  return (
    <div>
      {first && <div aria-hidden="true" style={{ height: 1, backgroundColor: slate[2], margin: `${spacing.sm} ${spacing.md}` }} />}
      <Menu position="right-start" offset={8} width={220} shadow="md" returnFocus withinPortal>
        <Tooltip label={group.label} position="right" openDelay={400} withArrow>
          <Menu.Target>
            <UnstyledButton
              aria-label={group.label}
              data-nav-group-icon={group.id}
              data-active={current || undefined}
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                width: `calc(100% - 2 * ${spacing.xs})`,
                margin: `0 ${spacing.xs}`,
                padding: `${spacing.sm} 0`,
                borderRadius: radius.sm,
                backgroundColor: current ? purple[0] : "transparent",
                color: current ? purple[7] : slate[6],
              }}
            >
              <Icon size={18} strokeWidth={2} />
            </UnstyledButton>
          </Menu.Target>
        </Tooltip>
        <Menu.Dropdown aria-label={group.label}>
          <Menu.Label>{group.label}</Menu.Label>
          {group.items.map((item) => {
            const ItemIcon = item.icon;
            const active = item.href === activeHref;
            if (item.status === "soon") {
              return (
                <Menu.Item key={item.href} leftSection={<ItemIcon size={16} />} disabled rightSection={soonLabel}>
                  {item.label}
                </Menu.Item>
              );
            }
            return (
              <Menu.Item
                key={item.href}
                leftSection={<ItemIcon size={16} />}
                aria-label={item.accessibleName}
                aria-current={active ? "page" : undefined}
                renderRoot={(props) => <Link to={item.href} {...props} />}
                style={active ? { backgroundColor: purple[0], color: purple[7], fontWeight: 600 } : undefined}
              >
                {item.label}
              </Menu.Item>
            );
          })}
        </Menu.Dropdown>
      </Menu>
    </div>
  );
}

function NavItem({
  item,
  collapsed,
  active,
  soonLabel,
  Link,
}: {
  item: NavItemConfig;
  collapsed: boolean;
  active: boolean;
  soonLabel: string;
  Link: LinkLike;
}) {
  const Icon = item.icon;
  const isSoon = item.status === "soon";

  const content = (
    <div
      style={{
        display: "flex",
        alignItems: "center",
        gap: spacing.sm,
        padding: `${spacing.sm} ${spacing.lg}`,
        margin: collapsed ? `0 ${spacing.xs}` : `0 ${spacing.sm}`,
        borderRadius: radius.sm,
        justifyContent: collapsed ? "center" : "flex-start",
        backgroundColor: active ? purple[0] : "transparent",
        color: active ? purple[7] : slate[6],
        fontWeight: active ? 600 : 400,
        fontSize: 14,
        opacity: isSoon ? 0.42 : 1,
        cursor: isSoon ? "default" : "pointer",
        whiteSpace: "nowrap",
      }}
    >
      <span style={{ position: "relative", display: "flex" }}>
        <Icon size={18} strokeWidth={2} />
      </span>
      {!collapsed && (
        // KAN-946 (§ i18n: no ellipsis on a label): a label longer than the
        // sidebar («Utilisateurs de la plateforme») wraps onto a second line,
        // a single long word hyphenated in the page's language — never cut.
        <span data-nav-label="" style={{ minWidth: 0, whiteSpace: "normal", lineHeight: 1.3, overflowWrap: "break-word", hyphens: "auto" }}>
          {item.label}
        </span>
      )}
      {!collapsed && isSoon && (
        <span
          style={{
            marginLeft: "auto",
            fontSize: 9,
            fontWeight: 700,
            letterSpacing: "0.5px",
            color: slate[4],
            border: `1px solid ${slate[2]}`,
            borderRadius: radius.full,
            padding: "1px 6px",
          }}
        >
          {soonLabel}
        </span>
      )}
    </div>
  );

  // KAN-946: collapsed, the entry shows its icon only (the tooltip is a
  // pointer's aid); its label is the link's accessible name — unless the app
  // gave it a fuller one, which it then has wide and collapsed (KAN-910).
  const name = item.accessibleName ?? (collapsed ? item.label : undefined);
  const inner = isSoon ? (
    <div role={name ? "link" : undefined} aria-disabled="true" aria-label={name}>{content}</div>
  ) : (
    <Link to={item.href} aria-label={name} aria-current={active ? "page" : undefined} style={{ textDecoration: "none", display: "block" }}>
      {content}
    </Link>
  );

  if (collapsed) {
    return (
      <Tooltip label={item.label} position="right" openDelay={400} withArrow>
        <div>{inner}</div>
      </Tooltip>
    );
  }
  return inner;
}
