import { Check } from "lucide-react";
import { purple, radius, slate, spacing, typography, white } from "../tokens";

/** Where a part of a process stands: still to do, done, or one the user may leave out. */
export type ProcessPartState = "open" | "done" | "optional";

export interface ProcessPart {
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
  /** Takes the user to the part. */
  onSelect: () => void;
}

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
          onClick={part.onSelect}
          style={{
            flex: "1 1 180px",
            minWidth: 0,
            display: "flex",
            alignItems: "center",
            gap: spacing.sm,
            padding: `${spacing.sm} ${spacing.md}`,
            border: `1px solid ${slate[2]}`,
            borderRadius: radius.lg,
            background: white,
            cursor: "pointer",
            textAlign: "left",
            fontFamily: "inherit",
          }}
        >
          <PartDot done={part.state === "done"} />
          <span style={{ minWidth: 0, display: "flex", flexDirection: "column" }}>
            <span style={{ fontSize: typography.bodyStrong.size, fontWeight: typography.bodyStrong.weight, color: slate[9] }}>{part.label}</span>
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
