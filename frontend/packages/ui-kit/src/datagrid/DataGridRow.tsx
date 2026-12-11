import { useEffect, useRef, useState, type ComponentType, type CSSProperties, type KeyboardEvent, type FocusEvent, type ReactNode, type RefObject } from "react";
import { slate } from "../tokens";
import type { DataGridSelectionProps } from "./DataGrid";
import { forwardRowClickToLink } from "./rowClick";

// A body row of DataGrid and its keys, split from DataGrid.tsx along the seam
// (KAN-617's size ratchet) when KAN-1101 gave the rows their keyboard.

export type LinkLike = ComponentType<{ to: string; children?: ReactNode; style?: CSSProperties; className?: string }>;

export function useRowKeys<T>({
  rowCount,
  scrollRef,
  scrollToIndex,
  selection,
  toggleOne,
}: {
  rowCount: number;
  scrollRef: RefObject<HTMLDivElement | null>;
  scrollToIndex: (index: number) => void;
  selection?: DataGridSelectionProps<T>;
  toggleOne: (id: string) => void;
}) {
  // KAN-1101 (§ Keyboard): one row at a time is in the tab order (a roving
  // tabindex); ↑ ↓ move the focus from row to row, scrolling a row outside the
  // rendered window into it first. Enter opens the row, ⌘↵ / Ctrl+↵ opens a row
  // with a link in a new tab, Space toggles the row's selection (it never opens
  // the row), Esc clears a selection before anything around the grid closes.
  const [focusIndex, setFocusIndex] = useState(0);
  const pendingFocus = useRef<number | null>(null);
  const tabStop = rowCount === 0 ? -1 : Math.min(focusIndex, rowCount - 1);
  const focusRow = (index: number) => {
    setFocusIndex(index);
    pendingFocus.current = index;
    scrollToIndex(index);
  };
  useEffect(() => {
    const index = pendingFocus.current;
    if (index === null || !scrollRef.current) return;
    const element = scrollRef.current.querySelector<HTMLElement>(`[data-row-index="${index}"]`);
    if (element) {
      pendingFocus.current = null;
      element.focus();
    }
  });
  const onRowKeyDown = (event: KeyboardEvent<HTMLDivElement>, index: number, href: string | undefined, rowId: string, activate?: () => void) => {
    // Esc while the grid holds a selection clears it, wherever in the row the focus is (the row's
    // checkbox, its ⋯ button): a selection is cleared before anything around the grid closes.
    // A key from a portaled child (the open ⋯ menu, a dialog a cell mounts) reaches the row through
    // React's tree but is not in the row's DOM: that Esc closes its own popup and keeps the selection.
    if (event.key === "Escape" && selection && selection.selectedIds.size > 0 && event.currentTarget.contains(event.target as Node)) {
      event.preventDefault();
      event.stopPropagation();
      selection.onSelectionChange(new Set());
      return;
    }
    // Any other key in a cell's own control (a checkbox, the row menu, a field) is that control's.
    if (event.target !== event.currentTarget) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const next = event.key === "ArrowDown" ? Math.min(index + 1, rowCount - 1) : Math.max(index - 1, 0);
      if (next !== index) focusRow(next);
    } else if (event.key === "Enter") {
      event.preventDefault();
      if (href && (event.metaKey || event.ctrlKey)) {
        window.open(href, "_blank", "noopener");
      } else if (href) {
        event.currentTarget.querySelector<HTMLAnchorElement>(":scope > a.dg-row-link")?.click();
      } else {
        activate?.();
      }
    } else if (event.key === " ") {
      event.preventDefault();
      if (selection) toggleOne(rowId);
    }
  };

  return { tabStop, setFocusIndex, onRowKeyDown };
}

export function Row({
  children,
  style,
  href,
  Link,
  onActivate,
  index,
  tabStop,
  holdsSelection,
  onFocus,
  onKeyDown,
}: {
  children: ReactNode;
  style: CSSProperties;
  href?: string;
  Link?: LinkLike;
  onActivate?: () => void;
  index: number;
  tabStop: boolean;
  /** The grid holds a selection: Esc on this row clears it and goes no further. */
  holdsSelection: boolean;
  onFocus: () => void;
  onKeyDown: (event: KeyboardEvent<HTMLDivElement>) => void;
}) {
  // KAN-1101: every row is reachable by keyboard; the grid's keys (DataGrid,
  // `onRowKeyDown`) are the same whether the row opens, is picked or neither.
  const focusProps = {
    tabIndex: tabStop ? 0 : -1,
    // Mantine's Modal closes on a capture-phase window listener a row's handler cannot stop; it
    // (and the kit's escapeOwnership) leave an Escape from an element carrying this flag alone.
    "data-mantine-stop-propagation": holdsSelection ? "true" : undefined,
    "data-row-index": index,
    onFocus: (event: FocusEvent<HTMLDivElement>) => {
      if (event.target === event.currentTarget) onFocus();
    },
    onKeyDown,
  };
  const rowStyle: CSSProperties = {
    ...style,
    display: "flex",
    alignItems: "center",
    borderBottom: `1px solid ${slate[1]}`,
    ...(onActivate && !href ? { cursor: "pointer" } : {}),
  };
  // "A link inside a cell wins over the row click" (§ The Data Grid) is
  // impossible if the row itself IS the `<a>` — a real link rendered by a
  // cell's own `cell` renderer would then be an invalid `<a>` nested inside
  // another `<a>`, and the browser resolves that by ignoring the inner one
  // entirely. Instead the row-level link is a plain sibling, absolutely
  // positioned to cover the row and placed FIRST in the DOM (`.dg-row-link`
  // in datagrid.css); cell content renders after it, unpositioned, so it
  // stays out of that stacking level UNLESS a specific cell explicitly
  // opts a real link/button into it with its own `position: relative` —
  // exactly the escape hatch a future "this cell IS a link" column needs.
  // KAN-946: a click a pinned (sticky) cell caught goes to the link (rowClick.ts).
  if (href) {
    const Component = Link ?? "a";
    return (
      <div role="row" style={rowStyle} className="dg-row" onClick={forwardRowClickToLink} {...focusProps}>
        <Component to={href} href={href} tabIndex={-1} aria-hidden="true" className="dg-row-link" />
        {children}
      </div>
    );
  }
  if (onActivate) {
    return (
      <div
        role="row"
        style={rowStyle}
        className="dg-row"
        onClick={onActivate}
        {...focusProps}
      >
        {children}
      </div>
    );
  }
  return (
    <div role="row" style={rowStyle} className="dg-row" {...focusProps}>
      {children}
    </div>
  );
}

