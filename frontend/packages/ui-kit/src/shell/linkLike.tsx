import type { ComponentType, CSSProperties, ReactNode } from "react";

/** What a kit part that links needs of the host's router link: react-router's `Link` fits. The kit knows no router. */
export type LinkLike = ComponentType<{
  to: string;
  children?: ReactNode;
  className?: string;
  style?: CSSProperties;
  "aria-current"?: "page" | "location";
  "aria-labelledby"?: string;
  "aria-describedby"?: string;
}>;

/** A plain `<a>`, for a host without a router. */
export const PlainLink: LinkLike = ({ to, children, ...props }) => (
  <a href={to} {...props}>
    {children}
  </a>
);
