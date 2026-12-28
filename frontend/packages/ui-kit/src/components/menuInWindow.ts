import type { FocusEvent } from "react";
import type { MenuProps } from "@mantine/core";

/** Room a menu keeps to the window's edge, in px: what Mantine's own sideways shift keeps. */
const WINDOW_EDGE = 5;

/**
 * KAN-1724 — a menu stays whole inside the window. Mantine opens it on the side with more room,
 * but gives it no greatest height: the row menu of a stock car (547 px) began above a laptop's
 * window, where neither the mouse nor scrolling reaches its first entries. The menu is now never
 * higher than the room it has, and scrolls (`MENU_DROPDOWN_STYLE`). Every `Menu` of the kit and the
 * app gets this from the theme, so no menu asks for it.
 */
export const MENU_IN_WINDOW: MenuProps["middlewares"] = {
  flip: { padding: WINDOW_EDGE },
  size: {
    padding: WINDOW_EDGE,
    apply({ availableHeight, elements }) {
      elements.floating.style.maxHeight = `${Math.max(0, Math.floor(availableHeight))}px`;
    },
  },
};

/** The wheel stays in the menu: at its end it does not move the page behind it. */
export const MENU_DROPDOWN_STYLE = { overflowY: "auto", overscrollBehavior: "contain" } as const;

/**
 * The arrow keys stop only at entries that can be used. At the first or the last of them the menu
 * scrolls to its end, so a heading above it, or an entry below it that cannot be used, shows with
 * its reason. Not on a press of the mouse: the entry would move from under it.
 */
export function showMenuEndOnFocus(event: FocusEvent<HTMLDivElement>) {
  if (!event.target.matches("[data-menu-item]:focus-visible")) return;
  const menu = event.currentTarget;
  const usable = menu.querySelectorAll("[data-menu-item]:not([data-disabled])");
  if (event.target === usable[0]) menu.scrollTop = 0;
  else if (event.target === usable[usable.length - 1]) menu.scrollTop = menu.scrollHeight;
}
