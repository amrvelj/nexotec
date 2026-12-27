import { useLayoutEffect, useRef, type RefObject } from "react";

/** Marks the content of a cell whose column has no width of its own; its value names the custom property the
 * measured width goes to, `--dg-col-fit-<value>`. */
export const FIT_ATTRIBUTE = "data-dg-fit";
/** On the table while it is measured: datagrid.css lets the marked content take its own width. */
const MEASURING_ATTRIBUTE = "data-dg-measuring";

/** The widest a column's content holds it open; a longer value ends in «…» unless there is spare width. */
const CONTENT_MIN_MAX = 240;
/** The widest a column starts at before the spare width is shared: one long note never takes the window. */
const CONTENT_BASIS_MAX = 480;

const fitVar = (name: string) => `--dg-col-fit-${name}`;

/** An unsized column's least width: its heading's (`headingMin`, KAN-578) or its content's, up to 240 px. */
export const contentMinWidth = (name: string, headingMin: string) =>
  `max(${headingMin}, min(var(${fitVar(name)}, 0px), ${CONTENT_MIN_MAX}px))`;

/** Where it starts before the spare width is shared (`columnFlex`): what its content needs. */
export const contentBasis = (name: string) => `min(var(${fitVar(name)}, 0px), ${CONTENT_BASIS_MAX}px)`;

/**
 * KAN-946 (ADR-NEW-946-e) — the columns without a width of their own shared the grid's width equally whatever they
 * held: a name was cut beside a column that stood empty. Each now starts from the width its content needs, measured
 * from the rows on screen when they arrive, and only the spare width is shared. Written to the table's custom
 * properties, never to React state, as the headings' own widths are (KAN-1158): no second commit. A column only
 * grows, so neither the next page nor a filter makes it jump back, and scrolling measures nothing.
 */
export function useContentWidths(scrollRef: RefObject<HTMLDivElement | null>, rows: unknown, columnsKey: string, drawn: boolean) {
  const known = useRef(new Map<string, number>());
  useLayoutEffect(() => {
    const table = drawn ? scrollRef.current?.querySelector<HTMLElement>('[role="table"]') : null;
    if (!table) return;
    const contents = table.querySelectorAll<HTMLElement>(`[${FIT_ATTRIBUTE}]`);
    if (contents.length === 0) return;
    // One write, one layout, then only reads.
    table.setAttribute(MEASURING_ATTRIBUTE, "");
    const widest = new Map(known.current);
    for (const content of contents) {
      const name = content.getAttribute(FIT_ATTRIBUTE)!;
      const width = Math.ceil(content.getBoundingClientRect().width);
      if (width > (widest.get(name) ?? 0)) widest.set(name, width);
    }
    table.removeAttribute(MEASURING_ATTRIBUTE);
    for (const [name, width] of widest) {
      if (width !== known.current.get(name)) table.style.setProperty(fitVar(name), `${width}px`);
    }
    known.current = widest;
  }, [scrollRef, rows, columnsKey, drawn]);
}
