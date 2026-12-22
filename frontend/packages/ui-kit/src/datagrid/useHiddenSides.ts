import { useCallback, useLayoutEffect, useState, type RefObject } from "react";

/**
 * KAN-924 / KAN-940 — which sides of a grid's scroll container have columns
 * scrolled out of view. The pinned column on such a side then draws its edge
 * and fades what passes beneath it (datagrid.css, keyed on the container's
 * `data-hidden-left/-right` and the cell's `data-pinned-edge`), so a value
 * half under the row menu («48'5…») reads as covered, not as the value
 * itself. Measured on scroll (`measureHiddenSides` is the container's
 * `onScroll`) and whenever the container or its table changes size.
 */
export function useHiddenSides(scrollRef: RefObject<HTMLDivElement | null>) {
  const [hiddenSides, setHiddenSides] = useState({ left: false, right: false });
  const measureHiddenSides = useCallback(() => {
    const element = scrollRef.current;
    if (!element) return;
    const left = element.scrollLeft > 0;
    const right = Math.ceil(element.scrollLeft + element.clientWidth) < element.scrollWidth;
    setHiddenSides((previous) => (previous.left === left && previous.right === right ? previous : { left, right }));
  }, [scrollRef]);
  useLayoutEffect(() => {
    measureHiddenSides();
    const element = scrollRef.current;
    if (!element || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measureHiddenSides);
    observer.observe(element);
    if (element.firstElementChild) observer.observe(element.firstElementChild);
    return () => observer.disconnect();
  }, [measureHiddenSides, scrollRef]);
  return { hiddenSides, measureHiddenSides };
}

/** The grid's own width, in steps of 20 px (the drawing's `autoAt` steps), for the automatic
 * columns (ADR-377 (6)); `null` until laid out (jsdom never is), when every column is drawn. */
export function useAvailableWidth(scrollRef: RefObject<HTMLDivElement | null>, enabled: boolean): number | null {
  const [width, setWidth] = useState<number | null>(null);
  useLayoutEffect(() => {
    const element = scrollRef.current;
    // Measured only on a grid with automatic columns: no other grid pays a render per 20 px.
    if (!enabled || !element || typeof ResizeObserver === "undefined") return;
    const measure = () => {
      const w = element.clientWidth;
      setWidth(w > 0 ? Math.floor(w / 20) * 20 : null);
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, [scrollRef, enabled]);
  return enabled ? width : null;
}
