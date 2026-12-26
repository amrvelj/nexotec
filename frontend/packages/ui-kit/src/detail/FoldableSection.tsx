import { useId, useState, type ReactNode } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import { slate, spacing, typography } from "../tokens";

export interface FoldableSectionProps {
  /** The section's name, translated by the caller ("Motor & Antrieb"). It
   * names the fold button too. */
  title: string;
  children: ReactNode;
  /** Open on first render (the default): a section folds away on request,
   * never hides what it holds until asked. Not persisted. */
  defaultOpen?: boolean;
  /** A stable name for the section (`data-section`), for the caller's tests
   * and layout. */
  sectionId?: string;
  /** KAN-1308: the caller holds the fold (with `onOpenChange`), so it can open the section itself:
   * a form opens «Weitere Angaben» when a refused save names a field inside it. */
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  /** KAN-1266: `page` is a section of a record that is one page instead of tabs (ADR-380 (9)): a
   * region named by its title, in the section title's size, its title row across the page with a
   * line under it. `form` (the default) is a group of fields in a form or sheet. */
  scope?: "form" | "page";
  /** KAN-1266: where the section stands, in one line beside its title while it is folded
   * («2 Termine gebucht»), translated by the caller. */
  state?: string;
  /** KAN-1266: the section does not fold: its title is a title, not a button. */
  alwaysOpen?: boolean;
}

/**
 * KAN-923 (Anto, 2026-12-08, option 1) — a named section of a long form or
 * sheet that folds away: the title is the button (`aria-expanded`), a
 * chevron says which way it goes. A folded section keeps its content
 * mounted, only hidden — a field's own state (a half-typed month) survives
 * folding, and what is not on screen is out of the accessibility tree.
 *
 * KAN-1266: also a section of a record's one page (`scope="page"`), which
 * says its `state` while folded and may be `alwaysOpen`.
 */
export function FoldableSection({
  title,
  children,
  defaultOpen = true,
  sectionId,
  open: heldOpen,
  onOpenChange,
  scope = "form",
  state,
  alwaysOpen = false,
}: FoldableSectionProps) {
  const [ownOpen, setOwnOpen] = useState(defaultOpen);
  const open = alwaysOpen || (heldOpen ?? ownOpen);
  const contentId = useId();
  const titleId = useId();
  const Chevron = open ? ChevronDown : ChevronRight;
  const page = scope === "page";
  const titleType = page ? typography.sectionTitle : typography.bodyStrong;
  const titleStyle = { fontSize: titleType.size, fontWeight: titleType.weight, color: slate[9] };
  const name = <span id={titleId}>{title}</span>;
  return (
    <section
      data-section={sectionId}
      aria-labelledby={page ? titleId : undefined}
      style={{ display: "flex", flexDirection: "column", gap: page ? spacing.md : spacing.sm }}
    >
      <div
        style={{
          display: "flex",
          alignItems: "baseline",
          gap: spacing.md,
          ...(page ? { borderBottom: `1px solid ${slate[2]}`, paddingBottom: spacing.sm } : {}),
        }}
      >
        {alwaysOpen ? (
          <div style={titleStyle}>{name}</div>
        ) : (
          <button
            type="button"
            onClick={() => {
              setOwnOpen(!open);
              onOpenChange?.(!open);
            }}
            aria-expanded={open}
            aria-controls={contentId}
            style={{
              display: "flex",
              alignItems: "center",
              gap: spacing.xs,
              flex: "0 0 auto",
              border: "none",
              background: "none",
              cursor: "pointer",
              padding: 0,
              fontFamily: "inherit",
              ...titleStyle,
            }}
          >
            <Chevron size={16} aria-hidden="true" color={slate[5]} />
            {name}
          </button>
        )}
        {state && !open && (
          <span
            data-section-state=""
            style={{ minWidth: 0, fontSize: typography.secondary.size, color: typography.secondary.color }}
          >
            {state}
          </span>
        )}
      </div>
      <div id={contentId} hidden={!open}>
        {children}
      </div>
    </section>
  );
}
