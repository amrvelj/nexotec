import type { ReactNode } from "react";
import { SlidersHorizontal } from "lucide-react";
import { purple, radius, slate, spacing, typography, white } from "../tokens";
import { PlainLink, type LinkLike } from "./linkLike";

export interface HintLineProps {
  /** What is set elsewhere, in one line. */
  children: ReactNode;
  /** The screen that changes it. */
  href: string;
  linkLabel: string;
  /** The host app's router link; a plain `<a>` without one. */
  linkComponent?: LinkLike;
}

/**
 * KAN-910 (ADR-486) — one read-only line on a screen saying what another screen sets, with the way there: the Grundwerte
 * above «Stundenansätze», the company data under «Adresse und Kontakt».
 */
export function HintLine({ children, href, linkLabel, linkComponent }: HintLineProps) {
  const Link = linkComponent ?? PlainLink;
  return (
    <div
      data-hint-line=""
      style={{
        display: "flex",
        flexWrap: "wrap",
        alignItems: "center",
        gap: spacing.sm,
        padding: `10px ${spacing.md}`,
        fontSize: typography.secondary.size,
        color: slate[6],
        background: white,
        border: `1px dashed ${slate[3]}`,
        borderRadius: radius.lg,
      }}
    >
      <SlidersHorizontal size={16} color={slate[4]} aria-hidden="true" style={{ flexShrink: 0 }} />
      <span>{children}</span>
      <Link to={href} style={{ color: purple[7], fontWeight: 600, textDecoration: "none" }}>
        {linkLabel}
      </Link>
    </div>
  );
}
