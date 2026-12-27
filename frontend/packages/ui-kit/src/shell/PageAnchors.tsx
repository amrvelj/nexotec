import { purple, radius, slate, typography } from "../tokens";
import { PlainLink, type LinkLike } from "./linkLike";

export interface PageAnchor {
  /** The id of the section's element. */
  id: string;
  label: string;
  /** The page's own address with the section's anchor. */
  href: string;
}

export interface PageAnchorsProps {
  /** The list's heading and the landmark's name («Auf dieser Seite»). Required: the kit ships no string. */
  label: string;
  anchors: PageAnchor[];
  /** The section the address names. */
  activeId?: string;
  /** The host app's router link; a plain `<a>` without one. */
  linkComponent?: LinkLike;
}

/** KAN-910 (ADR-486) — the sections of a long page as links to their anchors, the one the address names marked. */
export function PageAnchors({ label, anchors, activeId, linkComponent }: PageAnchorsProps) {
  const Link = linkComponent ?? PlainLink;
  return (
    <nav aria-label={label}>
      <div
        aria-hidden="true"
        style={{
          padding: "0 10px 6px",
          fontSize: typography.microLabel.size,
          fontWeight: typography.microLabel.weight,
          letterSpacing: typography.microLabel.letterSpacing,
          textTransform: "uppercase",
          color: slate[5],
        }}
      >
        {label}
      </div>
      {anchors.map((anchor) => {
        const isActive = anchor.id === activeId;
        return (
          <Link
            key={anchor.id}
            to={anchor.href}
            aria-current={isActive ? "location" : undefined}
            style={{
              display: "block",
              padding: "5px 10px",
              fontSize: typography.secondary.size,
              borderRadius: radius.sm,
              textDecoration: "none",
              color: isActive ? purple[7] : slate[6],
              background: isActive ? purple[0] : undefined,
              fontWeight: isActive ? 600 : 400,
            }}
          >
            {anchor.label}
          </Link>
        );
      })}
    </nav>
  );
}
