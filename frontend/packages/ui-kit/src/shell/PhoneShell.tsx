import type { ReactNode } from "react";
import { radius, slate, spacing, white } from "../tokens";

/**
 * The phone shell (KAN-814 part 4b; Anto, 2026-11-30: P1 and P2 are a phone-width web
 * layout in the same SPA, for the technician's routes only, under their own shell without
 * the sidebar — the UI spec's one exception to the 1280 × 720 minimum).
 *
 * A header (an optional back control, the title, optional actions at its end) above one
 * scrolling column no wider than a phone held upright. Neutral like the desktop top bar:
 * purple means a primary action and nothing else (tokens.css), so the header is never a
 * coloured bar. The kit ships no string: the back control's accessible name is the app's.
 */
export interface PhoneShellProps {
  title: ReactNode;
  /** The back control, drawn as a chevron; `label` is its accessible name and tooltip. */
  back?: { label: string; onClick: () => void };
  /** At the header's end (a menu, say). */
  actions?: ReactNode;
  children: ReactNode;
}

/** The column's widest: a large phone held upright. On a desktop the column stays centred. */
export const PHONE_COLUMN_MAX_WIDTH = 560;

export function PhoneShell({ title, back, actions, children }: PhoneShellProps) {
  return (
    <div
      data-testid="phone-shell"
      style={{ minHeight: "100dvh", background: slate[0], display: "flex", flexDirection: "column" }}
    >
      <header
        style={{
          position: "sticky",
          top: 0,
          zIndex: 10,
          background: white,
          borderBottom: `1px solid ${slate[2]}`,
        }}
      >
        <div
          style={{
            maxWidth: PHONE_COLUMN_MAX_WIDTH,
            margin: "0 auto",
            minHeight: 56,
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
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
                strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="m15 18-6-6 6-6" />
              </svg>
            </button>
          )}
          <h1
            style={{
              flex: 1,
              minWidth: 0,
              margin: 0,
              fontSize: 17,
              fontWeight: 600,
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
