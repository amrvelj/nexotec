import { useEffect, type ReactNode } from "react";
import { ChevronLeft } from "lucide-react";
import { radius, slate, spacing, typography, white, zIndex } from "../tokens";

/**
 * The phone shell (KAN-814 part 4b; ADR-245; Anto, 2026-11-30: P1 and P2 are a phone-width web
 * layout in the same SPA, for the technician's routes only, under their own shell without
 * the sidebar — the UI spec's one exception to the 1280 × 720 minimum).
 *
 * A header (an optional back control, the title, optional actions at its end), the notice slot
 * below it (ADR-084: the support-access banner and the deployment notice, as on the desktop, and
 * what was refused on another screen, KAN-1702),
 * and one scrolling column no wider than a phone held upright. Neutral like the desktop top
 * bar: purple means a primary action and nothing else (tokens.css), so the header is never a
 * coloured bar. The kit ships no string: the back control's accessible name is the app's.
 */
export interface PhoneShellProps {
  title: ReactNode;
  /** The back control, drawn as a chevron; `label` is its accessible name and tooltip. */
  back?: { label: string; onClick: () => void };
  /** At the header's end (a menu, say). */
  actions?: ReactNode;
  /** The notice slot (ADR-084), as `AppShell`'s: omitted when there is nothing to say. */
  notice?: ReactNode;
  /** KAN-924 — the browser tab's title, as `AppShell`'s: the app turns the
   * screen's name into it («Mein Tag · Nexotec»); unset, the title is left alone. */
  documentTitle?: string;
  children: ReactNode;
}

/** The column's widest: a large phone held upright. On a desktop the column stays centred. */
export const PHONE_COLUMN_MAX_WIDTH = 560;

/** The header's height, its border included. */
const HEADER_HEIGHT = 57;

/** Within the notice slot, what must be seen however far the page is scrolled (KAN-1702: a change refused
 * while its sender was on another screen): it stays below the header, and scrolls in itself when it is long. */
export function PhoneNoticeInSight({ children }: { children: ReactNode }) {
  return (
    <div style={{ position: "sticky", top: HEADER_HEIGHT, zIndex: zIndex.stickyBar, maxHeight: "50dvh", overflowY: "auto" }}>
      {children}
    </div>
  );
}

export function PhoneShell({ title, back, actions, notice, documentTitle, children }: PhoneShellProps) {
  useEffect(() => {
    if (documentTitle) document.title = documentTitle;
  }, [documentTitle]);
  return (
    <div
      data-testid="phone-shell"
      style={{ minHeight: "100dvh", background: slate[0], display: "flex", flexDirection: "column" }}
    >
      <header
        style={{
          position: "sticky",
          top: 0,
          zIndex: zIndex.stickyBar,
          background: white,
          borderBottom: `1px solid ${slate[2]}`,
        }}
      >
        <div
          style={{
            maxWidth: PHONE_COLUMN_MAX_WIDTH,
            margin: "0 auto",
            minHeight: HEADER_HEIGHT - 1,
            display: "flex",
            alignItems: "center",
            gap: spacing.sm,
            padding: `0 ${spacing.md}`,
          }}
        >
          {back && (
            <button
              type="button"
              onClick={back.onClick}
              aria-label={back.label}
              title={back.label}
              style={{
                border: "none",
                background: "transparent",
                cursor: "pointer",
                width: 44,
                height: 44,
                marginLeft: -10,
                display: "inline-flex",
                alignItems: "center",
                justifyContent: "center",
                color: slate[9],
                borderRadius: radius.md,
              }}
            >
              <ChevronLeft size={22} aria-hidden="true" />
            </button>
          )}
          <h1
            title={typeof title === "string" ? title : undefined}
            style={{
              flex: 1,
              minWidth: 0,
              margin: 0,
              fontSize: typography.sectionTitle.size,
              fontWeight: typography.sectionTitle.weight,
              letterSpacing: typography.sectionTitle.letterSpacing,
              color: slate[9],
              overflow: "hidden",
              textOverflow: "ellipsis",
              whiteSpace: "nowrap",
            }}
          >
            {title}
          </h1>
          {actions}
        </div>
      </header>
      {notice}
      <main
        style={{
          flex: 1,
          width: "100%",
          maxWidth: PHONE_COLUMN_MAX_WIDTH,
          margin: "0 auto",
          padding: spacing.md,
          boxSizing: "border-box",
        }}
      >
        {children}
      </main>
    </div>
  );
}
