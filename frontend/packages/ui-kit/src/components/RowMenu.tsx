import { forwardRef, Fragment, useEffect, useRef, useState, type ButtonHTMLAttributes, type ReactNode } from "react";
import { Menu } from "@mantine/core";
import { Check, ExternalLink, Link as LinkIcon, MoreHorizontal } from "lucide-react";
import { radius, semantic, slate } from "../tokens";
import { EDIT_SHORTCUT_ATTRIBUTE, EDIT_SHORTCUT_EVENT } from "../shell/shortcuts";

export interface RowMenuAction {
  label: string;
  icon: ReactNode;
  onClick: () => void;
  /** Shown-and-explained, never hidden (§ ADR-061 / The Data Grid — row
   * menu). A disabled item with no reason is a defect, not a shortcut. */
  disabled?: boolean;
  disabledReason?: string;
  /** § Keyboard, `E` (KAN-946): this action edits the entity — the shortcut runs it. Set only on
   * a real edit (opens the entity's editor); the `edit` group also holds changes such as «Übernehmen»
   * or «Aktivieren», which a single key must never fire. */
  shortcut?: "edit";
}

/**
 * § ADR-061 — "the row menu is the single definition of what can be done
 * to an entity; both surfaces render from it." The five groups, always in
 * this order, a divider between any two non-empty ones, an empty group
 * simply omitted (no heading, no divider for it). `destructive` gets its
 * own colour treatment automatically — that IS the reason it is its own
 * group rather than the last few items of `exportPrint`.
 */
export interface RowMenuGroups {
  navigate?: RowMenuAction[];
  edit?: RowMenuAction[];
  createFrom?: RowMenuAction[];
  exportPrint?: RowMenuAction[];
  destructive?: RowMenuAction[];
}

/** The texts of the two link items, in the UI language (the kit ships none, KAN-422). */
export interface RowMenuLinkLabels {
  openInNewTab: string;
  copyLink: string;
  /** Shown in place of `copyLink` once the link is on the clipboard, before the menu closes. */
  linkCopied: string;
}

/** § FR-UI-05 (KAN-947) — the row's own URL. Given, «In neuem Tab öffnen» and «Link kopieren» follow
 * the caller's first navigate item, its «Öffnen» (the skeleton's «Open ↵ · Open in new tab · Copy
 * link»), before any other navigate item such as «Kontakt öffnen» or «Präsentieren»; with no navigate
 * item of the caller's, they form the group on their own. */
export interface RowMenuLink {
  href: string;
  labels: RowMenuLinkLabels;
}

export interface RowMenuProps {
  groups: RowMenuGroups;
  ariaLabel: string;
  link?: RowMenuLink;
  /** Defaults to the grid's own `⋯` icon-button trigger. A detail screen's
   * overflow (§ ADR-061: "one primary, one alternative, and an overflow
   * carrying the entity's full row menu") passes its own trigger here —
   * same groups, same order, same disabled-with-explanation entries,
   * because both surfaces render from this one component. */
  trigger?: ReactNode;
}

const GROUP_ORDER: (keyof RowMenuGroups)[] = ["navigate", "edit", "createFrom", "exportPrint", "destructive"];

/** How long «Link kopiert» stays on screen before the menu closes. */
const COPIED_FEEDBACK_MS = 1200;

type MenuEntry = RowMenuAction & { key: string; keepOpen?: boolean };

export function RowMenu({ groups, ariaLabel, trigger, link }: RowMenuProps) {
  const [opened, setOpened] = useState(false);
  const [copied, setCopied] = useState(false);
  const closeTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => () => clearTimeout(closeTimer.current), []);
  const onOpenedChange = (next: boolean) => {
    setOpened(next);
    if (!next) {
      clearTimeout(closeTimer.current);
      setCopied(false);
    }
  };
  const copyLink = (href: string) => {
    const absolute = new URL(href, window.location.href).href;
    const close = () => onOpenedChange(false);
    // The clipboard needs a secure context; without one there is nothing to confirm.
    if (!navigator.clipboard) return close();
    navigator.clipboard.writeText(absolute).then(
      () => {
        setCopied(true);
        closeTimer.current = setTimeout(close, COPIED_FEEDBACK_MS);
      },
      close
    );
  };

  const linkEntries: MenuEntry[] = link
    ? [
        {
          key: "__openInNewTab",
          label: link.labels.openInNewTab,
          icon: <ExternalLink size={16} />,
          onClick: () => void window.open(link.href, "_blank", "noopener"),
        },
        {
          key: "__copyLink",
          label: copied ? link.labels.linkCopied : link.labels.copyLink,
          icon: copied ? <Check size={16} /> : <LinkIcon size={16} />,
          onClick: () => copyLink(link.href),
          keepOpen: true,
        },
      ]
    : [];
  const sections = GROUP_ORDER.map((key) => {
    const own: MenuEntry[] = (groups[key] ?? []).map((action) => ({ ...action, key: action.label }));
    return {
      key,
      actions: key === "navigate" ? [...own.slice(0, 1), ...linkEntries, ...own.slice(1)] : own,
      destructive: key === "destructive",
    };
  }).filter((section) => section.actions.length > 0);

  // § Keyboard, `E` (KAN-946): «edit the focused row / record» is this menu's action marked
  // `shortcut: "edit"`, when enabled — the shell asks the focused row's menu, else the record header's.
  const markedEdit = groups.edit?.find((action) => action.shortcut === "edit" && !action.disabled);
  const hasEdit = markedEdit !== undefined;
  const editRef = useRef<HTMLSpanElement>(null);
  const runEdit = useRef<(() => void) | undefined>(undefined);
  runEdit.current = markedEdit?.onClick;
  useEffect(() => {
    const element = editRef.current;
    if (!element) return;
    const listener = () => runEdit.current?.();
    element.addEventListener(EDIT_SHORTCUT_EVENT, listener);
    return () => element.removeEventListener(EDIT_SHORTCUT_EVENT, listener);
  }, [hasEdit]);

  // KAN-1649 (ADR-104): every entry hidden for a role leaves nothing to open — so no trigger either.
  if (sections.length === 0) return null;

  return (
    <>
      {hasEdit && <span ref={editRef} hidden {...{ [EDIT_SHORTCUT_ATTRIBUTE]: "" }} />}
      <Menu shadow="md" width={220} position="bottom-end" withinPortal opened={opened} onChange={onOpenedChange}>
      <Menu.Target>{trigger ?? <DefaultTrigger ariaLabel={ariaLabel} />}</Menu.Target>
      {/* React events bubble through the portal: an item's click, Enter or
          Space must not also reach a row that activates on them (KAN-252). */}
      <Menu.Dropdown
        onClick={(e) => e.stopPropagation()}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") e.stopPropagation();
        }}
      >
        {sections.map((section, index) => (
          <Fragment key={section.key}>
            {index > 0 && <Menu.Divider />}
            {section.actions.map((action) => (
              <Menu.Item
                key={action.key}
                leftSection={action.icon}
                closeMenuOnClick={action.keepOpen ? false : undefined}
                disabled={action.disabled}
                onClick={action.disabled ? undefined : action.onClick}
                color={section.destructive ? "red" : undefined}
              >
                <div>
                  <div>{action.label}</div>
                  {action.disabled && action.disabledReason && (
                    <div style={{ fontSize: 11, color: slate[4], fontWeight: 400 }}>{action.disabledReason}</div>
                  )}
                </div>
              </Menu.Item>
            ))}
          </Fragment>
        ))}
      </Menu.Dropdown>
      </Menu>
    </>
  );
}

// KAN-252 — Mantine's `Menu.Target` opens the menu by cloning its child with
// an `onClick`, a `ref` and its aria attributes. The trigger must take and
// forward all three; one that drops them renders a button that opens nothing.
// The click and the Enter/Space key stop here so they never reach a grid row
// that activates on click or Enter (`onRowActivate`) or is itself a link.
type DefaultTriggerProps = ButtonHTMLAttributes<HTMLButtonElement> & { ariaLabel: string };

const DefaultTrigger = forwardRef<HTMLButtonElement, DefaultTriggerProps>(function DefaultTrigger(
  { ariaLabel, onClick, onKeyDown, style, ...rest },
  ref
) {
  return (
    <button
      {...rest}
      ref={ref}
      type="button"
      aria-label={ariaLabel}
      onClick={(e) => {
        e.preventDefault();
        e.stopPropagation();
        onClick?.(e);
      }}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") e.stopPropagation();
        onKeyDown?.(e);
      }}
      style={{
        border: "none",
        background: "none",
        cursor: "pointer",
        color: slate[4],
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        width: 28,
        height: 28,
        borderRadius: radius.sm,
        ...style,
      }}
    >
      <MoreHorizontal size={18} />
    </button>
  );
});

// Re-exported so a caller that wants the destructive colour token to match
// this menu's own (e.g. a confirm dialog after clicking a destructive
// action) doesn't have to guess which semantic entry it used.
export const ROW_MENU_DESTRUCTIVE_COLOR = semantic.destructive.text;
