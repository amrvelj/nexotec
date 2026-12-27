import type { ReactNode } from "react";
import { ArrowLeft } from "lucide-react";
import { slate, typography } from "../tokens";
import { PlainLink, type LinkLike } from "./linkLike";

export interface BackLinkProps {
  /** The page above this one. */
  href: string;
  /** Its name («Erweitert»). */
  children: ReactNode;
  /** The host app's router link; a plain `<a>` without one. */
  linkComponent?: LinkLike;
}

/** KAN-910 (ADR-486) — the way back above a page's title, to the overview it was opened from («← Erweitert»). */
export function BackLink({ href, children, linkComponent }: BackLinkProps) {
  const Link = linkComponent ?? PlainLink;
  return (
    <Link
      to={href}
      style={{
        display: "inline-flex",
        alignItems: "center",
        gap: 6,
        marginBottom: 6,
        fontSize: typography.secondary.size,
        fontWeight: 500,
        color: slate[6],
        textDecoration: "none",
      }}
    >
      <ArrowLeft size={16} aria-hidden="true" />
      {children}
    </Link>
  );
}
