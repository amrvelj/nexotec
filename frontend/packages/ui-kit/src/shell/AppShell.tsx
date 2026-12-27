import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { slate, spacing } from "../tokens";
import { BreadcrumbProvider, type BreadcrumbSegment } from "./BreadcrumbContext";
import { Sidebar, type SidebarProps } from "./Sidebar";
import { Topbar, type TopbarProps } from "./Topbar";
import { handleShortcutKey } from "./shortcuts";
import { processBarScrollArea } from "../components/StickyActionFooter";
import { ShortcutSheet, type ShortcutSheetLabels } from "./ShortcutSheet";

/** Below this window width the sidebar is narrow whatever the user chose. */
export const AUTO_COLLAPSE_BREAKPOINT = 1280;

/** The free strip under every page, in px: `<main>`'s bottom padding. */
const MAIN_FOOT = 60;

export interface AppShellProps {
  sidebar: Omit<SidebarProps, "collapsed" | "onToggleCollapsed">;
  topbar: Omit<TopbarProps, "breadcrumb">;
  /** Persisted (not runtime-forced) collapse state — e.g. from
   * user_preference scope "ui". AppShell layers the <1280px auto-collapse
   * on top of this without writing back to it (§ Sidebar: "Auto-collapse
   * below 1280px viewport width. This is a runtime override, not a
   * preference write — restoring width restores the user's chosen state"). */
  collapsed: boolean;
  onToggleCollapsed: () => void;
  /** A persistent strip between the top bar and the content region — an
   * `EnvironmentNotice` saying something about this deployment the user
   * would otherwise mistake for a defect (KAN-275: staging runs no outbox
   * worker). Outside the scrolling `<main>`, so it stays in view; omitted
   * on every deployment that has nothing to say. */
  notice?: ReactNode;
  /** KAN-924 — the browser tab's title for the screen the user is on: the
   * app turns the screen's name (the breadcrumb's last segment, else the
   * breadcrumb root's label) into its text («Lagerbestand · Nexotec»). The kit
   * ships no string, so without it the document title is left alone. */
  documentTitle?: (page: string) => string;
  /** KAN-946 — the texts of the sheet `?` opens (§ Keyboard: «A discoverability sheet opens
   * with `?`»); the kit ships no string, so without them `?` does nothing. */
  shortcutSheet?: ShortcutSheetLabels;
  children: ReactNode;
}

/** The screen's name: the breadcrumb's last segment, the root's label on the
 * landing page (whose breadcrumb is empty). */
export function screenName(segments: BreadcrumbSegment[], rootLabel: string | undefined): string | undefined {
  const last = segments[segments.length - 1];
  if (last === undefined) return rootLabel;
  return typeof last === "string" ? last : last.label;
}

/**
 * The three-part shell (§ Application Shell): sidebar + topbar + content,
 * plus an optional `notice` strip between topbar and content (ADR-084).
 * "The shell never scrolls; only the content region does."
 *
 * The notice's measured height is published on the content column as the
 * CSS custom property `--shell-notice-height` (0px when there is none), so
 * anything that sizes itself against the viewport minus the topbar —
 * OverviewShellRegion's sticky region — can subtract it and keep filling
 * <main> exactly, with no residual scroll.
 */
export function AppShell({
  sidebar,
  topbar,
  collapsed,
  onToggleCollapsed,
  notice,
  documentTitle,
  shortcutSheet,
  children,
}: AppShellProps) {
  const [sheetOpen, setSheetOpen] = useState(false);
  const [breadcrumb, setBreadcrumb] = useState<BreadcrumbSegment[]>([]);
  const page = screenName(breadcrumb, topbar.breadcrumbRoot?.label);
  useEffect(() => {
    if (documentTitle && page) document.title = documentTitle(page);
  }, [documentTitle, page]);
  const noticeRef = useRef<HTMLDivElement>(null);
  const [noticeHeight, setNoticeHeight] = useState(0);
  const [narrowViewport, setNarrowViewport] = useState(
    () => typeof window !== "undefined" && window.innerWidth < AUTO_COLLAPSE_BREAKPOINT
  );

  useEffect(() => {
    const handleResize = () => setNarrowViewport(window.innerWidth < AUTO_COLLAPSE_BREAKPOINT);
    window.addEventListener("resize", handleResize);
    return () => window.removeEventListener("resize", handleResize);
  }, []);

  // Layout effect, so the first painted frame already carries the height;
  // keyed on presence, not identity (the app builds a new element every
  // render), so the observer attaches once and catches text and wrap
  // changes itself. getBoundingClientRect keeps sub-pixel heights.
  const hasNotice = notice != null && notice !== false;
  useLayoutEffect(() => {
    const element = noticeRef.current;
    if (!element) {
      setNoticeHeight(0);
      return;
    }
    const measure = () => setNoticeHeight(element.getBoundingClientRect().height);
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, [hasNotice]);

  useEffect(() => {
    // § Keyboard (KAN-946): `[`, `/`, `N`, `E`, `?` — shortcuts.ts says what each does and when not.
    const handleKeydown = (event: KeyboardEvent) => {
      handleShortcutKey(event, {
        onToggleSidebar: onToggleCollapsed,
        onShowSheet: shortcutSheet ? () => setSheetOpen(true) : undefined,
      });
    };
    window.addEventListener("keydown", handleKeydown);
    return () => window.removeEventListener("keydown", handleKeydown);
  }, [onToggleCollapsed, shortcutSheet]);

  return (
    <BreadcrumbProvider value={setBreadcrumb}>
      <div style={{ display: "flex", height: "100vh", backgroundColor: slate[0] }}>
        <Sidebar {...sidebar} collapsed={collapsed || narrowViewport} onToggleCollapsed={onToggleCollapsed} />
        <div
          style={{
            flex: 1,
            display: "flex",
            flexDirection: "column",
            minWidth: 0,
            ["--shell-notice-height" as string]: `${noticeHeight}px`,
          }}
        >
          <Topbar {...topbar} breadcrumb={breadcrumb} />
          {hasNotice && (
            <div ref={noticeRef} style={{ flexShrink: 0 }}>
              {notice}
            </div>
          )}
          <main
            style={{
              flex: 1,
              // KAN-1376: the scroll area holds its absolutely positioned content too — a field's visually
              // hidden hint else belongs to the document and makes the whole shell scroll.
              position: "relative",
              overflowY: "auto",
              padding: `${spacing.xl} ${spacing.xl} ${MAIN_FOOT}px`,
              // KAN-1293: a process bar in here sticks to the window's bottom, not to this foot's inner edge.
              ...processBarScrollArea(MAIN_FOOT),
            }}
          >
            {children}
          </main>
          {shortcutSheet && <ShortcutSheet opened={sheetOpen} onClose={() => setSheetOpen(false)} labels={shortcutSheet} />}
        </div>
      </div>
    </BreadcrumbProvider>
  );
}
