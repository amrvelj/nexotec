import type { CSSProperties, ReactNode } from "react";
import { VisuallyHidden } from "@mantine/core";
import { radius, slate, spacing, white } from "../tokens";
import { AUTO_COLLAPSE_BREAKPOINT } from "./AppShell";
import { PHONE_COLUMN_MAX_WIDTH } from "./PhoneShell";
import { SIDEBAR_WIDTH_COLLAPSED, SIDEBAR_WIDTH_EXPANDED } from "./Sidebar";

/**
 * KAN-946 (ADR-NEW-946) — what stands in for a screen while it loads (UI/UX Specification, § Feedback: «Any load over
 * ~200ms — shaped like the real content. Spinners are only for in-place actions inside a button»).
 * `ShellSkeleton` is the whole window while the session is read, `PageSkeleton` the content area while a
 * page or its record is fetched, `PhoneSkeleton` the technician's phone. Each says `label` («Lädt…», the
 * app's: the kit ships no string) to a screen reader once and hides its shapes from it.
 */
export interface LoadingSkeletonProps {
  label: string;
}

export interface PageSkeletonProps extends LoadingSkeletonProps {
  /** `list`: a title over a grid. `record`: a detail screen's header card, tabs and cards. */
  shape?: "list" | "record";
}

/** One grey shape. slate[2], as the grid's skeleton rows: slate[1] is not seen on white (KAN-917). */
function Bone({ width, height, style }: { width: number | string; height: number; style?: CSSProperties }) {
  return <div style={{ width, maxWidth: "100%", height, borderRadius: radius.sm, backgroundColor: slate[2], flexShrink: 0, ...style }} />;
}

function Card({ children, style }: { children: ReactNode; style?: CSSProperties }) {
  return (
    <div style={{ backgroundColor: white, border: `1px solid ${slate[2]}`, borderRadius: radius.lg, padding: spacing.lg, ...style }}>
      {children}
    </div>
  );
}

function Status({ label, style, children }: LoadingSkeletonProps & { style?: CSSProperties; children: ReactNode }) {
  return (
    <div role="status" data-loading-skeleton="" style={style}>
      <VisuallyHidden>{label}</VisuallyHidden>
      <div aria-hidden="true" style={{ display: "contents" }}>
        {children}
      </div>
    </div>
  );
}

const stack = (gap: string): CSSProperties => ({ display: "flex", flexDirection: "column", gap });

function PageShapes({ shape = "list" }: { shape?: "list" | "record" }) {
  if (shape === "record") {
    return (
      <div style={stack(spacing.lg)}>
        <Card style={{ display: "flex", alignItems: "center", gap: spacing.lg }}>
          <Bone width={54} height={54} style={{ borderRadius: radius.lg }} />
          <div style={{ ...stack(spacing.sm), flex: 1 }}>
            <Bone width={260} height={22} />
            <Bone width={140} height={14} />
          </div>
          <Bone width={110} height={36} style={{ borderRadius: radius.md }} />
        </Card>
        <div style={{ display: "flex", gap: spacing.lg }}>
          {[80, 96, 72, 88].map((width) => (
            <Bone key={width} width={width} height={14} />
          ))}
        </div>
        {[4, 3].map((lines) => (
          <Card key={lines} style={stack(spacing.md)}>
            <Bone width={160} height={16} />
            {Array.from({ length: lines }, (_, line) => (
              <Bone key={line} width={line % 2 ? "45%" : "60%"} height={12} />
            ))}
          </Card>
        ))}
      </div>
    );
  }
  return (
    <div style={stack(spacing.lg)}>
      <Bone width={220} height={26} />
      <Card style={{ padding: 0 }}>
        <div style={{ display: "flex", gap: spacing.md, padding: spacing.md, borderBottom: `1px solid ${slate[2]}` }}>
          <Bone width={64} height={16} />
          <Bone width={96} height={16} />
          <Bone width={240} height={16} style={{ marginLeft: "auto" }} />
        </div>
        {Array.from({ length: 8 }, (_, row) => (
          <div key={row} style={{ display: "flex", gap: spacing.md, padding: `14px ${spacing.md}`, borderBottom: `1px solid ${slate[1]}` }}>
            {Array.from({ length: 5 }, (_, cell) => (
              <Bone key={cell} width={160} height={12} style={{ flex: "0 1 160px" }} />
            ))}
          </div>
        ))}
      </Card>
    </div>
  );
}

export function PageSkeleton({ label, shape }: PageSkeletonProps) {
  return (
    <Status label={label}>
      <PageShapes shape={shape} />
    </Status>
  );
}

/** The three parts of `AppShell` where they will stand, so nothing moves when the real ones arrive. */
export function ShellSkeleton({ label }: LoadingSkeletonProps) {
  const narrow = window.innerWidth < AUTO_COLLAPSE_BREAKPOINT;
  return (
    <Status label={label} style={{ display: "flex", height: "100vh", overflow: "hidden", backgroundColor: slate[0] }}>
      <div
        style={{
          ...stack(spacing.lg),
          width: narrow ? SIDEBAR_WIDTH_COLLAPSED : SIDEBAR_WIDTH_EXPANDED,
          flexShrink: 0,
          boxSizing: "border-box",
          padding: `${spacing.lg} ${narrow ? "18px" : spacing.lg}`,
          backgroundColor: white,
          borderRight: `1px solid ${slate[2]}`,
        }}
      >
        <Bone width={narrow ? 28 : 130} height={28} />
        {Array.from({ length: 9 }, (_, entry) => (
          <Bone key={entry} width={narrow ? 28 : entry % 2 ? "55%" : "70%"} height={14} />
        ))}
      </div>
      <div style={{ flex: 1, minWidth: 0 }}>
        <div
          style={{
            height: 60,
            boxSizing: "border-box",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            padding: `0 ${spacing.xl}`,
            backgroundColor: white,
            borderBottom: `1px solid ${slate[2]}`,
          }}
        >
          <Bone width={560} height={38} style={{ borderRadius: radius.md, flexShrink: 1 }} />
        </div>
        <div style={{ padding: spacing.xl }}>
          <PageShapes />
        </div>
      </div>
    </Status>
  );
}

/** `PhoneShell`'s header and a column of cards. */
export function PhoneSkeleton({ label }: LoadingSkeletonProps) {
  return (
    <Status label={label} style={{ minHeight: "100dvh", backgroundColor: slate[0] }}>
      <div style={{ height: 56, boxSizing: "border-box", padding: "18px 16px", backgroundColor: white, borderBottom: `1px solid ${slate[2]}` }}>
        <Bone width={150} height={20} />
      </div>
      <div style={{ ...stack(spacing.md), maxWidth: PHONE_COLUMN_MAX_WIDTH, margin: "0 auto", padding: spacing.md, boxSizing: "border-box" }}>
        {[0, 1, 2].map((card) => (
          <Card key={card} style={stack(spacing.md)}>
            <Bone width="50%" height={16} />
            <Bone width="80%" height={12} />
          </Card>
        ))}
      </div>
    </Status>
  );
}
