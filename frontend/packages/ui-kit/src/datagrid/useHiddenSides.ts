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
