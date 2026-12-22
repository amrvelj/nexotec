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
}

/**
 * KAN-923 (Anto, 2026-12-08, option 1) — a named section of a long form or
 * sheet that folds away: the title is the button (`aria-expanded`), a
 * chevron says which way it goes. A folded section keeps its content
 * mounted, only hidden — a field's own state (a half-typed month) survives
 * folding, and what is not on screen is out of the accessibility tree.
 */
export function FoldableSection({ title, children, defaultOpen = true, sectionId, open: heldOpen, onOpenChange }: FoldableSectionProps) {
  const [ownOpen, setOwnOpen] = useState(defaultOpen);
  const open = heldOpen ?? ownOpen;
  const contentId = useId();
  const Chevron = open ? ChevronDown : ChevronRight;
  return (
    <section data-section={sectionId} style={{ display: "flex", flexDirection: "column", gap: spacing.sm }}>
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
          alignSelf: "flex-start",
          border: "none",
          background: "none",
          cursor: "pointer",
          padding: 0,
          fontSize: typography.bodyStrong.size,
          fontWeight: typography.bodyStrong.weight,
          color: slate[9],
        }}
      >
        <Chevron size={16} aria-hidden="true" color={slate[5]} />
        <span>{title}</span>
      </button>
      <div id={contentId} hidden={!open}>
        {children}
      </div>
    </section>
  );
}
