import { useId, type ReactNode } from "react";
import { Button, Progress } from "@mantine/core";
import { ChevronRight } from "lucide-react";
import { radius, slate, typography } from "../tokens";
import { PlainLink, type LinkLike } from "./linkLike";
import "./sectionCards.css";

export interface SectionCard {
  id: string;
  /** The page the card opens. */
  href: string;
  /** The section's icon, 18 px. */
  icon: ReactNode;
  name: string;
  /** What the section holds, and what is still open there. */
  line: string;
  /** The section's state beside its name (a kit `Badge`). */
  badge?: ReactNode;
  /** The card stands at full width and its way on is a button: the one section to finish first. */
  next?: { actionLabel: string; progress?: { done: number; total: number; label: string } };
}

export interface SectionCardsProps {
  /** The group's heading, and its landmark's name. */
  heading: string;
  cards: SectionCard[];
  /** The host app's router link; a plain `<a>` without one. */
  linkComponent?: LinkLike;
}

/**
 * KAN-910 (ADR-486) — one group of an overview page: a heading and a card per section, each card one link to the
 * section's page, named by the section and described by its line. An overview is several of these under each other
 * (Verwaltung › Erweitert). The kit knows no router: the host passes its link.
 */
export function SectionCards({ heading, cards, linkComponent }: SectionCardsProps) {
  const headingId = useId();
  const Link = linkComponent ?? PlainLink;
  return (
    <section aria-labelledby={headingId}>
      <h2
        id={headingId}
        style={{
          margin: "0 0 8px",
          fontSize: typography.microLabel.size,
          fontWeight: typography.microLabel.weight,
          letterSpacing: typography.microLabel.letterSpacing,
          textTransform: "uppercase",
          color: slate[5],
        }}
      >
        {heading}
      </h2>
      <ul className="section-cards">
        {cards.map((card) => (
          <li key={card.id} data-wide={card.next ? "" : undefined}>
            {card.next ? <NextCard card={card} next={card.next} Link={Link} /> : <OpenCard card={card} Link={Link} />}
          </li>
        ))}
      </ul>
    </section>
  );
}

function OpenCard({ card, Link }: { card: SectionCard; Link: LinkLike }) {
  const nameId = useId();
  const lineId = useId();
  return (
    <Link to={card.href} className="section-card" aria-labelledby={nameId} aria-describedby={lineId}>
      <CardIcon>{card.icon}</CardIcon>
      <span style={{ flex: 1, minWidth: 0 }}>
        <CardText card={card} nameId={nameId} lineId={lineId} />
      </span>
      <ChevronRight size={16} color={slate[4]} aria-hidden="true" style={{ flexShrink: 0, alignSelf: "center" }} />
    </Link>
  );
}

function NextCard({ card, next, Link }: { card: SectionCard; next: NonNullable<SectionCard["next"]>; Link: LinkLike }) {
  const nameId = useId();
  const lineId = useId();
  const { progress } = next;
  return (
    <div className="section-card" role="group" aria-labelledby={nameId} aria-describedby={lineId} style={{ alignItems: "center", flexWrap: "wrap" }}>
      <CardIcon>{card.icon}</CardIcon>
      <div style={{ flex: "1 1 260px", minWidth: 0 }}>
        <CardText card={card} nameId={nameId} lineId={lineId} />
        {progress && (
          <div style={{ display: "flex", alignItems: "center", gap: 12, marginTop: 8 }}>
            <Progress.Root size={6} radius="xl" w="100%" maw={360}>
              {/* `withAria` would say «25%» over the label. */}
              <Progress.Section
                value={progress.total === 0 ? 0 : (progress.done / progress.total) * 100}
                withAria={false}
                role="progressbar"
                aria-labelledby={nameId}
                aria-valuemin={0}
                aria-valuemax={progress.total}
                aria-valuenow={progress.done}
                aria-valuetext={progress.label}
              />
            </Progress.Root>
            <span style={{ flexShrink: 0, fontSize: typography.meta.size, color: slate[6] }}>{progress.label}</span>
          </div>
        )}
      </div>
      <Button renderRoot={(props) => <Link {...props} to={card.href} />}>{next.actionLabel}</Button>
    </div>
  );
}

function CardIcon({ children }: { children: ReactNode }) {
  return (
    <span
      aria-hidden="true"
      style={{
        flexShrink: 0,
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        width: 36,
        height: 36,
        color: slate[6],
        background: slate[1],
        borderRadius: radius.md,
      }}
    >
      {children}
    </span>
  );
}

function CardText({ card, nameId, lineId }: { card: SectionCard; nameId: string; lineId: string }) {
  return (
    <>
      <span style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 8 }}>
        <span id={nameId} style={{ fontSize: typography.bodyStrong.size, fontWeight: typography.bodyStrong.weight, color: slate[9] }}>
          {card.name}
        </span>
        {card.badge}
      </span>
      <span id={lineId} style={{ display: "block", marginTop: 2, fontSize: typography.secondary.size, color: slate[5] }}>
        {card.line}
      </span>
    </>
  );
}
