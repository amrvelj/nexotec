import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { X } from "lucide-react";
import { radius, shadow, slate, spacing, white, zIndex } from "../tokens";
import { closeAllEntries, popEntry, pushEntry } from "./overlayStack";
import { escapeBelongsToAPopupInside } from "./escapeOwnership";
import { initialFocusTarget } from "./initialFocus";
import { PROCESS_BAR_NO_FOOT } from "../components/StickyActionFooter";

/** The layer's close button: its distance from the corner and its size, in px. */
const CLOSE_BUTTON_INSET = 16;
const CLOSE_BUTTON_SIZE = 32;

export interface OverlayEntry {
  /** Unique per push — used as the React key and as the target of a
   * `pop`/`replaceTop` call from outside the stack's own top-of-stack
   * assumption isn't needed for anything today, but the key still has to
   * be stable and unique per open screen. */
  key: string;
  /** The caller's own screen content, rendered as a normal React subtree —
   * NOT a route. It renders because it's a value in this stack, never
   * because a URL changed underneath it. A screen that reads its own id
   * from `useParams()` when navigated to normally needs a second,
   * prop-driven entry point to be usable here; that migration belongs to
   * whichever module first opens it as an overlay, not to this component. */
  content: ReactNode;
  /** § U-11 — fired exactly once, when THIS layer closes (top-of-stack
   * `pop()`, or swept up in `closeAll()`). The caller's chance to
   * invalidate whatever query the screen underneath should now see fresh.
   * Never call this from inside the overlay's own content as a manual
   * refetch trigger — the whole point of a callback here, instead of the
   * underlying screen guessing when to refetch on its own, is that this
   * fires reliably on every close path, including closeAll(). */
  onClose?: () => void;
}

interface OverlayContextValue {
  stack: OverlayEntry[];
  push: (entry: OverlayEntry) => void;
  /** Closes exactly the top layer — the only layer it is ever coherent to
   * close on its own, since anything below it in the stack is, by
   * definition, still covered by something else. */
  pop: () => void;
  closeAll: () => void;
}

const OverlayContext = createContext<OverlayContextValue | null>(null);

/** KAN-1286 (ADR-401) — a layer's content may be asked before the layer's own close button or Escape closes
 * it: `() => true` lets it close; `false` keeps it open, the content having taken over (it asks
 * whether to discard what was typed, and closes itself once the user agrees). A `pop()` the content
 * calls itself is never asked. */
export type OverlayCloseGuard = () => boolean;

export interface OverlayLayerValue {
  setGuard: (guard: OverlayCloseGuard | null) => void;
}

/** The layer a component renders in; null on the page itself. Not of the kit's public surface. */
export const OverlayLayerContext = createContext<OverlayLayerValue | null>(null);

/**
 * KAN-1286 — registers `guard` for the overlay layer this component renders in, asked before the
 * layer's close button or Escape closes it. Outside an overlay (the same screen rendered inline on a
 * page) it does nothing. Pass `null` while there is nothing to ask about.
 */
export function useOverlayCloseGuard(guard: OverlayCloseGuard | null): void {
  const layer = useContext(OverlayLayerContext);
  const latest = useRef(guard);
  latest.current = guard;
  const active = guard !== null;
  useEffect(() => {
    if (!layer || !active) return;
    layer.setGuard(() => (latest.current ? latest.current() : true));
    return () => layer.setGuard(null);
  }, [layer, active]);
}

/**
 * § ADR-059 — The Overlay. "Opening a record from inside a process renders
 * it as an overlay on top, not a navigation. Losing a half-built offer is
 * a defect, not a trade-off." This is a query-context stack, not URL
 * manipulation — the naive "set the hash, set it back" approach fires the
 * router and destroys the screen underneath, which is the exact bug this
 * component exists to prevent. Every layer below the top stays MOUNTED
 * (`display: none`, not unmounted) while covered, so its own state (a
 * half-filled form two layers down) survives however many screens get
 * opened on top of it.
 */
export function OverlayProvider({
  children,
  closeLabel,
}: {
  children: ReactNode;
  /** The fixed close button's accessible name, translated by the caller —
   * the kit ships no English of its own (KAN-364). */
  closeLabel: string;
}) {
  const [stack, setStack] = useState<OverlayEntry[]>([]);

  // KAN-1331: what had the focus when a layer opened, by layer key; it gets it back on closing.
  const openers = useRef(new Map<string, HTMLElement>());
  const push = useCallback((entry: OverlayEntry) => {
    const opener = document.activeElement;
    if (opener instanceof HTMLElement && opener !== document.body) openers.current.set(entry.key, opener);
    setStack((current) => pushEntry(current, entry));
  }, []);

  const pop = useCallback(() => {
    setStack((current) => {
      const { next, closed } = popEntry(current);
      closed?.onClose?.();
      return next;
    });
  }, []);

  // KAN-1286: the guards the layers' content registered, by layer key; asked only by the layer's
  // own close button and Escape.
  const guards = useRef(new Map<string, OverlayCloseGuard>());
  const layerValues = useRef(new Map<string, OverlayLayerValue>());
  const layerValue = (key: string): OverlayLayerValue => {
    let value = layerValues.current.get(key);
    if (!value) {
      value = {
        setGuard: (guard) => {
          if (guard) guards.current.set(key, guard);
          else guards.current.delete(key);
        },
      };
      layerValues.current.set(key, value);
    }
    return value;
  };
  const stackRef = useRef(stack);
  stackRef.current = stack;
  const requestCloseTop = useCallback(() => {
    const top = stackRef.current[stackRef.current.length - 1];
    const guard = top ? guards.current.get(top.key) : undefined;
    if (guard && !guard()) return;
    pop();
  }, [pop]);

  const closeAll = useCallback(() => {
    setStack((current) => {
      const { closedInOrder } = closeAllEntries(current);
      closedInOrder.forEach((entry) => entry.onClose?.());
      return [];
    });
  }, []);

  // Escape closes the top layer only — never a full closeAll from one
  // keypress, which would silently discard whatever the layers below were
  // mid-way through too. And only when nothing inside the layer takes the
  // Escape for itself (KAN-605): an Escape that dismisses a popover,
  // dropdown, menu or modal, clears a search or cancels an inline edit
  // belongs to that, not to the overlay.
  const topLayerRef = useRef<HTMLDivElement | null>(null);
  const topCloseRef = useRef<HTMLButtonElement | null>(null);

  // KAN-946: a layer that opens takes the focus — its content's
  // `data-autofocus` field, else, while the focus is still outside the layer
  // (on the button that opened it, now covered), its first field. This runs
  // after the content's own mount effects, so a grid's Action Bar focusing
  // its search on mount never wins over the field the screen is about.
  // A layer uncovered again by a `pop()` keeps whatever it had.
  const focusedLayers = useRef(new Set<string>());
  const topKey = stack.length > 0 ? stack[stack.length - 1].key : null;
  useEffect(() => {
    const open = new Set(stack.map((entry) => entry.key));
    focusedLayers.current.forEach((key) => {
      if (!open.has(key)) focusedLayers.current.delete(key);
    });
    [guards.current, layerValues.current].forEach((byKey) =>
      Array.from(byKey.keys()).forEach((key) => {
        if (!open.has(key)) byKey.delete(key);
      }),
    );
    // The focus went with the closed layer: back to what opened it (the lowest of several closed at once).
    const closed = Array.from(openers.current).filter(([key]) => !open.has(key));
    closed.forEach(([key]) => openers.current.delete(key));
    if (closed.length > 0 && document.activeElement === document.body) closed[0][1].focus({ preventScroll: true });
    const layer = topLayerRef.current;
    if (topKey === null || !layer || focusedLayers.current.has(topKey)) return;
    focusedLayers.current.add(topKey);
    const marked = layer.querySelector<HTMLElement>("[data-autofocus]");
    if (!marked && layer.contains(document.activeElement)) return;
    initialFocusTarget(layer, topCloseRef.current)?.focus({ preventScroll: true });
  }, [stack, topKey]);
  useEffect(() => {
    if (stack.length === 0) return;
    // Two phases. The capture listener reads whether a popup inside the
    // layer is open *before* any handler runs: a Select closes its dropdown
    // in React's keydown handler, which flushes synchronously, so at bubble
    // time its input would already read closed. The bubble listener decides,
    // after content had its turn: content that handles Escape itself claims
    // it with `preventDefault()` (InlineEditField's cancel, the Action Bar's
    // search clear, an open kit panel — `useEscapeClosesPanel`).
    let ownedByPopup = false;
    const onKeyDownCapture = (event: KeyboardEvent) => {
      if (event.key === "Escape") ownedByPopup = escapeBelongsToAPopupInside(event.target, topLayerRef.current);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || event.isComposing) return;
      const claimed = ownedByPopup || event.defaultPrevented;
      ownedByPopup = false;
      if (!claimed) requestCloseTop();
    };
    window.addEventListener("keydown", onKeyDownCapture, { capture: true });
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("keydown", onKeyDownCapture, { capture: true });
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [stack.length, requestCloseTop]);

  return (
    <OverlayContext.Provider value={{ stack, push, pop, closeAll }}>
      {children}
      {stack.map((entry, index) => (
        <div
          key={entry.key}
          ref={index === stack.length - 1 ? topLayerRef : undefined}
          role="dialog"
          aria-modal="true"
          // Every layer stays in the tree; only the top one paints and can
          // receive input — "re-render targets the top layer" in practice
          // means covered layers never repaint just because the stack
          // above them changed, since CSS (not unmounting) is what hides
          // them.
          style={{
            display: index === stack.length - 1 ? "block" : "none",
            position: "fixed",
            inset: 0,
            // Below Mantine's modal and popover layers, so whatever the
            // content opens in Mantine's portal paints above it (KAN-594).
            zIndex: zIndex.overlay + index,
            backgroundColor: white,
            overflow: "auto",
            // KAN-1293: a scroll area of its own, with no bottom padding for a process bar to cross.
            ...PROCESS_BAR_NO_FOOT,
          }}
        >
          {/* Same fixed-corner convention as PresentMode's own exit
              button — content never has to build its own close affordance
              to be usable inside this. */}
          <button
            ref={index === stack.length - 1 ? topCloseRef : undefined}
            type="button"
            onClick={requestCloseTop}
            aria-label={closeLabel}
            style={{
              position: "fixed",
              top: CLOSE_BUTTON_INSET,
              right: CLOSE_BUTTON_INSET,
              zIndex: zIndex.overlay + index + 1,
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              width: CLOSE_BUTTON_SIZE,
              height: CLOSE_BUTTON_SIZE,
              border: `1px solid ${slate[2]}`,
              borderRadius: radius.full,
              background: white,
              color: slate[6],
              cursor: "pointer",
              boxShadow: shadow.md,
            }}
          >
            <X size={16} />
          </button>
          <OverlayLayerContext.Provider value={layerValue(entry.key)}>{entry.content}</OverlayLayerContext.Provider>
        </div>
      ))}
    </OverlayContext.Provider>
  );
}

// The layer's close button sits in the content's top-right corner (OverlayContent keeps clear of it).
const CLOSE_BUTTON_CLEARANCE = CLOSE_BUTTON_INSET + CLOSE_BUTTON_SIZE + CLOSE_BUTTON_INSET;
// The foot of the page, as the shell's main area leaves it (AppShell).
const PAGE_FOOT = 60;

/**
 * KAN-948 — a screen shown in an overlay layer gets the page's padding there:
 * the layer itself is bare (a configurator brings its own), so a detail screen
 * pushed as `content` touched the window's edge. The same padding as the
 * shell's main area (AppShell), with the right side kept clear of the layer's
 * own close button.
 */
export function OverlayContent({ children }: { children: ReactNode }) {
  return (
    <div
      data-overlay-content=""
      style={{ padding: `${spacing.xl} ${CLOSE_BUTTON_CLEARANCE}px ${PAGE_FOOT}px ${spacing.xl}` }}
    >
      {children}
    </div>
  );
}

export function useOverlay(): OverlayContextValue {
  const ctx = useContext(OverlayContext);
  if (!ctx) throw new Error("useOverlay must be used within an OverlayProvider");
  return ctx;
}
