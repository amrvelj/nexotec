import type { CSSProperties } from "react";
import { purple, slate, spacing } from "../tokens";

/**
 * § UI/UX Core Principles — Detail Screens, "Tabs" row: underline style,
 * purple.6 under the active tab, horizontally scrollable, never wrapped to
 * two rows. One look for the two tab bars — `DetailTabs`, whose tabs switch
 * a panel, and `LinkTabs`, whose tabs are pages (ADR-266) — so they cannot
 * drift apart.
 */
export const tabRowStyle: CSSProperties = {
  display: "flex",
  gap: spacing.lg,
  overflowX: "auto",
  overflowY: "hidden",
  whiteSpace: "nowrap",
  borderBottom: `1px solid ${slate[2]}`,
};

export function tabStyle(isActive: boolean): CSSProperties {
  return {
    display: "flex",
    alignItems: "center",
    gap: 6,
    flexShrink: 0,
    padding: `${spacing.sm} 2px`,
    marginBottom: -1,
    borderBottom: `2px solid ${isActive ? purple[6] : "transparent"}`,
    fontSize: 14,
    fontWeight: isActive ? 600 : 500,
    color: isActive ? slate[9] : slate[5],
  };
}
