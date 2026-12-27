import { useContext, type CSSProperties, type ReactNode } from "react";
import { slate, typography } from "../tokens";
import { OverlayLayerContext } from "./Overlay";

export interface PageTitleProps {
  children: ReactNode;
  id?: string;
  /** 2 for a title that stands over another screen's own: a menu's name above a record's page (KAN-910). */
  order?: 1 | 2;
  /** Beside the title on its line (a detail header's baseline row): the layout stays the caller's. */
  style?: CSSProperties;
}

/**
 * KAN-946 (ADR-NEW-946-c) — the name of a screen (UI/UX Specification, § Typography: «Page title, 22px / 700 / −0.4px — Screen H1, one
 * per screen»): the page's one `h1`, on a list, a detail screen (`DetailHeader` draws it), a settings page and the
 * sign-in. A record opened over a screen (ADR-059's overlay) is an `h2`: the screen under it is still the page.
 */
export function PageTitle({ children, id, order = 1, style }: PageTitleProps) {
  const Heading = useContext(OverlayLayerContext) || order === 2 ? "h2" : "h1";
  return (
    <Heading
      id={id}
      style={{
        margin: 0,
        fontSize: typography.pageTitle.size,
        fontWeight: typography.pageTitle.weight,
        letterSpacing: typography.pageTitle.letterSpacing,
        lineHeight: 1.35,
        color: slate[9],
        ...style,
      }}
    >
      {children}
    </Heading>
  );
}
