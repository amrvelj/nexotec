// The grid's placeholder bodies: skeleton rows while a page loads and the
// empty state when a page has none — split from DataGrid.tsx (KAN-617's size
// limit) along that seam; neither knows anything about columns or rows.
import { radius, slate, spacing } from "../tokens";
import type { EmptyStateConfig } from "./types";

/** How many skeleton rows stand in for a page while it loads (KAN-917). */
export const SKELETON_ROWS = 8;

export function SkeletonRow({ height, top, columns }: { height: number; top: number; columns: number }) {
  return (
    <div
      data-testid="datagrid-skeleton-row"
      style={{
        position: "absolute",
        top,
        left: 0,
        width: "100%",
        height,
        display: "flex",
        alignItems: "center",
        gap: spacing.md,
        padding: `0 ${spacing.md}`,
        borderBottom: `1px solid ${slate[1]}`,
      }}
    >
      {Array.from({ length: Math.min(columns, 5) }).map((_, i) => (
        <div
          key={i}
          style={{
            height: 12,
            flex: 1,
            maxWidth: 160,
            borderRadius: radius.sm,
            // KAN-917: slate[1] on the grid's white was not seen as anything at all.
            backgroundColor: slate[2],
          }}
        />
      ))}
    </div>
  );
}

export function EmptyState({ config }: { config: EmptyStateConfig }) {
  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        gap: spacing.sm,
        padding: `${spacing.xl} ${spacing.xl} 60px`,
        textAlign: "center",
      }}
    >
      <div style={{ color: slate[4] }}>{config.icon}</div>
      <div style={{ fontSize: 16, fontWeight: 600, color: slate[9] }}>{config.title}</div>
      <div style={{ fontSize: 14, color: slate[5], maxWidth: 360 }}>{config.description}</div>
      {config.action}
    </div>
  );
}

