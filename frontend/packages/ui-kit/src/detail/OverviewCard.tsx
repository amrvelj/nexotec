import type { ReactNode } from "react";
import { radius, shadow, slate, spacing, typography, white } from "../tokens";

export interface OverviewCardProps {
  title: string;
  /** WP-8 PR-2 — the container workspace's own status badge
   * (Erforderlich/Optional/Platzhalter, confirmed live), rendered beside
   * the title. Optional: most Overview-tab cards (Contact 360, Stock)
   * have no such concept and simply omit it. */
  badge?: ReactNode;
  children: ReactNode;
}

/**
 * § UI/UX Core Principles — Detail Screens, "Overview tab": "a titled
 * group of key–value rows". The two-column responsive grid these cards
 * sit in is the caller's layout (a plain CSS grid), since that's page
 * composition, not something this primitive needs to own.
 */
export function OverviewCard({ title, badge, children }: OverviewCardProps) {
  return (
    <div
      style={{
        borderRadius: radius.lg,
        boxShadow: shadow.sm,
        border: `1px solid ${slate[2]}`,
        backgroundColor: white,
        padding: spacing.lg,
        display: "flex",
        flexDirection: "column",
        gap: spacing.sm,
      }}
    >
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: spacing.sm }}>
        <div
          style={{
            fontSize: typography.microLabel.size,
            fontWeight: typography.microLabel.weight,
            letterSpacing: typography.microLabel.letterSpacing,
            textTransform: "uppercase" as const,
            color: typography.microLabel.color,
          }}
        >
          {title}
        </div>
        {badge}
      </div>
      <div style={{ display: "flex", flexDirection: "column" }}>{children}</div>
    </div>
  );
}

export interface KeyValueRowProps {
  /** A string, or a hinted label (the app's `useFieldHint()`, KAN-511): a
   * read-only value keeps the hint its input carries. */
  label: NonNullable<ReactNode>;
  children: ReactNode;
}

/** "micro-label section title, slate.5 key on the left, value right-
 * aligned in weight 500." Value rendering (including the italic slate.3
 * "Not set" empty state) is the child's responsibility — typically an
 * InlineEditField. */
export function KeyValueRow({ label, children }: KeyValueRowProps) {
  return (
    <div
      style={{
        display: "flex",
        alignItems: "center",
        justifyContent: "space-between",
        gap: spacing.md,
        padding: `${spacing.sm} 0`,
        borderBottom: `1px solid ${slate[1]}`,
        minHeight: 40,
      }}
    >
      <span style={{ fontSize: 13, color: slate[5], flexShrink: 0 }}>{label}</span>
      <div style={{ flex: 1, textAlign: "right", fontWeight: 500, fontSize: 14, color: slate[9] }}>{children}</div>
    </div>
  );
}

/** KAN-1265 PR 7 (the car page's «Verlauf»): the fixed width of a history row's date column, so the
 * texts start in one line whatever the day. */
export const HISTORY_DATE_COLUMN_WIDTH = 74;

export interface HistoryListProps {
  children: ReactNode;
}

/** The rows of a history card (an `OverviewCard`), one list, oldest first as the caller orders them. */
export function HistoryList({ children }: HistoryListProps) {
  return (
    <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "flex", flexDirection: "column", gap: spacing.sm }}>
      {children}
    </ul>
  );
}

export interface HistoryRowProps {
  /** The day, already formatted by the caller (the kit formats nothing). */
  date: string;
  /** What happened, in the user's language. */
  children: ReactNode;
}

/** One entry of a history card: the day in a fixed slate.5 column, then what happened, left-aligned
 * in regular weight (the design board's «Verlauf»). */
export function HistoryRow({ date, children }: HistoryRowProps) {
  return (
    <li style={{ display: "flex", gap: spacing.sm, fontSize: 13, color: slate[9] }}>
      <span
        style={{ flex: `0 0 ${HISTORY_DATE_COLUMN_WIDTH}px`, color: slate[5], fontVariantNumeric: "tabular-nums" }}
      >
        {date}
      </span>
      <span style={{ fontWeight: 400 }}>{children}</span>
    </li>
  );
}
