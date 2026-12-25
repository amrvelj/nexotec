import type { ComponentType } from "react";

export type NavIcon = ComponentType<{ size?: number; strokeWidth?: number }>;

export interface NavItemConfig {
  label: string;
  /** The entry's accessible name where its label alone does not say where it
   * leads: two groups may each hold a «Verkauf» (KAN-910). It contains the
   * label, so speech control still finds the entry by what is on screen. */
  accessibleName?: string;
  href: string;
  icon: NavIcon;
  /** "soon" renders at 42% opacity with a SOON chip and isn't clickable —
   * § Sidebar: "Modules not yet built... stay visible deliberately, the
   * roadmap is part of the product story." */
  status?: "active" | "soon";
}

/** A compact state marker (KAN-223: the status page's indicator — a green
 * dot, or a warning/destructive dot with a count). The app decides who sees
 * it; the label is its accessible name (no kit string). Since KAN-910 it sits
 * on the account cluster (`SidebarProps.accountIndicator`), not on a nav entry. */
export interface SidebarIndicator {
  tone: "success" | "warning" | "destructive";
  /** Shown beside the dot when above zero. */
  count?: number;
  /** The accessible name and tooltip, e.g. "Status: 2 items need attention". */
  label: string;
}

/** A group that is always open: a micro-label heading over its entries. */
export interface PlainNavGroupConfig {
  /** Micro-label group heading, e.g. "MASTER DATA" — uppercased by the
   * component, pass the plain label. Omit for a single top-level entry
   * that sits above the labelled groups with no heading of its own (the
   * Dashboard nav item is the only current case) — the collapsed-sidebar
   * divider line is skipped for it too, since there's nothing above it to
   * divide from. */
  label?: string;
  items: NavItemConfig[];
  collapsible?: false;
}

/**
 * A group whose heading opens and closes it (KAN-910, ADR-265). The app owns
 * whether it is open (`open` + `onOpenChange`): the kit draws the state and
 * reports the user's toggle, nothing else, and stores nothing. Wide, the
 * heading is a button over its entries and sticks to the foot of the
 * navigation area while the entries above it do not fit; narrow, the group is
 * one icon (`icon`, `label` as tooltip) opening a flyout of its entries.
 * Not named `collapsed`: that word is the narrow sidebar's.
 */
export interface CollapsibleNavGroupConfig {
  collapsible: true;
  /** Stable and unique among the groups: the key and the `aria-controls` target. */
  id: string;
  /** The heading, the narrow icon's accessible name and tooltip, and the flyout's heading. */
  label: string;
  icon: NavIcon;
  items: NavItemConfig[];
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export type NavGroupConfig = PlainNavGroupConfig | CollapsibleNavGroupConfig;

/** An entry of the account menu, under the e-mail address and above sign-out;
 * the label comes translated from the app. A screen is a link (`href`; KAN-910:
 * «Mein Konto», «Status»), so it opens with a middle click too. An entry that
 * opens no screen — KAN-946, «Alle Grid-Layouts zurücksetzen», which asks
 * first — is an action the caller runs (`onSelect`), a menu button. */
export type SidebarAccountEntry =
  | { label: string; href: string; icon: NavIcon; onSelect?: never }
  | { label: string; onSelect: () => void; icon: NavIcon; href?: never };
