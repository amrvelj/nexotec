import { Check } from "lucide-react";
import { purple, radius, slate, spacing, typography, white } from "../tokens";

/** Where a part of a process stands: still to do, done, one the user may leave out, or one shown
 * but not usable yet («later»: the process's shape is on screen before the part is built). */
export type ProcessPartState = "open" | "done" | "optional" | "later";

interface ProcessPartBase {
  id: string;
  /** The part's name, translated by the caller. */
  label: string;
  state: ProcessPartState;
  /** The state in words, translated by the caller. Not drawn (the dot says it): it is what a
   * screen reader hears after the name. */
  stateLabel: string;
  /** The line under the name: what was chosen once the part is done, or a word about an open
   * part («Freiwillig»). Omitted, the tile shows its name only. */
  detail?: string;
}

/** A part the user can go to: the tile takes them there. A «later» part goes nowhere, so it has
 * no `onSelect` — a tile that is shown as unusable cannot be wired to act. */
export type ProcessPart =
  | (ProcessPartBase & { state: "open" | "done" | "optional"; /** Takes the user to the part. */ onSelect: () => void })
  | (ProcessPartBase & { state: "later"; onSelect?: never });

const DOT = "22px";

/** The dot of a tile: empty while the part is open, a tick on the primary colour once done. */
function PartDot({ done }: { done: boolean }) {
  return (
    <span
      aria-hidden="true"
      style={{
        flex: "0 0 auto",
        width: DOT,
        height: DOT,
        borderRadius: radius.full,
        display: "inline-flex",
        alignItems: "center",
        justifyContent: "center",
        border: `1px solid ${done ? purple[6] : slate[3]}`,
        background: done ? purple[6] : white,
        color: white,
      }}
    >
      {done && <Check size={14} strokeWidth={3} />}
    </span>
  );
}

/**
 * ADR-380 (2), KAN-1260 (Anto, 22.12.2026): the parts of a process on one page, as a row of tiles
 * above them — each names its part, shows with its dot whether it is open or done, and jumps to
 * it. The page keeps every part on screen: the row is the overview, not a step line (no order,
 * no «current» tile).
 *
 * KAN-1265 PR 10 (ADR-429; Anto, 24.12.2026, ruling x): a «later» part is drawn muted, its
 * `detail` saying why («kommt bald»), and does nothing. It stays focusable (`aria-disabled`, not
 * `disabled`), so a screen reader reaching the row hears that part and its state too.
 */
export function ProcessParts({ parts, label }: { parts: ProcessPart[]; label: string }) {
  return (
    <nav aria-label={label} style={{ display: "flex", flexWrap: "wrap", gap: spacing.sm }}>
      {parts.map((part) => (
        <button
          key={part.id}
          type="button"
          data-part={part.id}
          data-part-state={part.state}
          aria-label={`${part.label}: ${part.detail && part.state === "done" ? `${part.detail}, ` : ""}${part.stateLabel}`}
          aria-disabled={part.state === "later" ? true : undefined}
          onClick={part.state === "later" ? undefined : part.onSelect}
          style={{
            flex: "1 1 180px",
            minWidth: 0,
            display: "flex",
            alignItems: "center",
            gap: spacing.sm,
            padding: `${spacing.sm} ${spacing.md}`,
            border: `1px solid ${slate[2]}`,
            borderRadius: radius.lg,
            background: part.state === "later" ? slate[0] : white,
            cursor: part.state === "later" ? "default" : "pointer",
            textAlign: "left",
            fontFamily: "inherit",
          }}
        >
          <PartDot done={part.state === "done"} />
          <span style={{ minWidth: 0, display: "flex", flexDirection: "column" }}>
            <span style={{ fontSize: typography.bodyStrong.size, fontWeight: typography.bodyStrong.weight, color: part.state === "later" ? slate[5] : slate[9] }}>
              {part.label}
            </span>
            {part.detail && (
              <span
                data-part-detail=""
                style={{ fontSize: typography.meta.size, color: typography.meta.color, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}
              >
                {part.detail}
              </span>
            )}
          </span>
        </button>
      ))}
    </nav>
  );
}
