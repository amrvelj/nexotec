import { memo, useEffect, useRef, type ReactNode } from "react";
import { slate, slate25, white } from "../tokens";
import { PINNED_HEADING_Z } from "./DataGridHeader";

/** The selection column of the DataGrid (KAN-591): its header and body cells and the row's
 * checkbox. Split out of `DataGrid.tsx` along this seam (KAN-617's size ratchet, KAN-1178). */
export const SELECTION_COLUMN_WIDTH = 40;

/** Memoised (KAN-1158): the grid hands it a stable `onChange`, so a grid render
 * that changes nothing of the selection leaves it alone. */
export const SelectHeaderCell = memo(function SelectHeaderCell({
  checked,
  indeterminate,
  label,
  onChange,
  pinnedEdge,
}: {
  checked: boolean;
  indeterminate: boolean;
  label: string;
  onChange: () => void;
  pinnedEdge?: "left" | "right";
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (inputRef.current) inputRef.current.indeterminate = indeterminate;
  }, [indeterminate]);
  return (
    <div
      role="columnheader"
      data-pinned-edge={pinnedEdge}
      style={{
        position: "sticky",
        left: 0,
        zIndex: PINNED_HEADING_Z,
        width: SELECTION_COLUMN_WIDTH,
        flex: `0 0 ${SELECTION_COLUMN_WIDTH}px`,
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        backgroundColor: slate25,
        borderBottom: `1px solid ${slate[2]}`,
      }}
    >
      <input type="checkbox" checked={checked} ref={inputRef} onChange={onChange} aria-label={label} />
    </div>
  );
});

/** The body's selection cell — laid out like `SelectHeaderCell`: centred,
 * no padding, no ellipsis (KAN-591). The generic `Cell` pads
 * `spacing.sm spacing.md` and clips with `text-overflow: ellipsis`; in the
 * 40 px column the padding plus the checkbox overflowed it, and the browser
 * drew a stray «…» beside every row's checkbox. */
export function SelectCell({ children, pinnedEdge, background }: { children: ReactNode; pinnedEdge?: "left" | "right"; background?: string }) {
  return (
    <div
      role="cell"
      data-pinned-edge={pinnedEdge}
      data-dg-own-click=""
      style={{
        position: "sticky",
        left: 0,
        backgroundColor: background ?? white,
        width: SELECTION_COLUMN_WIDTH,
        flex: `0 0 ${SELECTION_COLUMN_WIDTH}px`,
        minWidth: SELECTION_COLUMN_WIDTH,
        // The body row centres its cells (`alignItems: center`); the header
        // row stretches them. Stretched, the sticky white column covers the
        // row's whole height, as the padded Cell did, so content scrolled
        // under it sideways never shows above or below the checkbox.
        alignSelf: "stretch",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
      }}
    >
      {children}
    </div>
  );
}

export function SelectRowCheckbox({ checked, label, onChange, holdsSelection }: { checked: boolean; label: string; onChange: () => void; holdsSelection: boolean }) {
  // Sits in the sticky SelectCell (`position: sticky`), which already paints above
  // `.dg-row-link` — see Row's own comment. `stopPropagation` is a
  // defensive backstop, not what makes this clickable.
  // KAN-1101: Mantine's Modal reads this flag on the key's own target, so the checkbox carries it
  // as its row does while the grid holds a selection (Esc clears the selection, not the dialog).
  return (
    <input
      type="checkbox"
      checked={checked}
      onChange={onChange}
      aria-label={label}
      onClick={(e) => e.stopPropagation()}
      data-mantine-stop-propagation={holdsSelection ? "true" : undefined}
    />
  );
}
