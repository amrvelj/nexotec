import type { Ref } from "react";
import { purple, semantic } from "../tokens";

/**
 * The line that says a field's save was refused (KAN-1825): the text, and «reload» beside it when
 * the caller offers one (a stale version). One drawing for `InlineEditField` and for the app's fields
 * that save at once, so a fix here reaches every refusal (ADR-534).
 *
 * The reload button claims the mouse press (`onMouseDown` prevented): pressing it must not blur an
 * open editor first, whose blur would send the refused value again and take the button away before
 * the click. `data-field-refusal` marks the line, so a field can tell focus moving into it from focus
 * leaving the field.
 */
/** «Reload» comes with its label, so no caller can draw it without words (`ui-i18n-kit.md`). */
export type RefusalReload =
  | { onReload: () => void; reloadLabel: string }
  | { onReload?: undefined; reloadLabel?: string };

/** The reload props for a caller holding the two apart: both, or none. */
export function reloadOf(onReload: (() => void) | undefined, reloadLabel: string | undefined): RefusalReload {
  return onReload && reloadLabel ? { onReload, reloadLabel } : {};
}

export function RefusalLine({
  text,
  textId,
  onReload,
  reloadLabel,
  reloadRef,
  flush = false,
}: {
  text: string;
  /** The text's id, for a popover that is labelled by it. */
  textId?: string;
  reloadRef?: Ref<HTMLButtonElement>;
  /** No space above: the line sits in a popover, not under the field. */
  flush?: boolean;
} & RefusalReload) {
  return (
    <div
      role="alert"
      data-field-refusal
      style={{
        fontSize: 12,
        color: semantic.destructive.text,
        marginTop: flush ? 0 : 4,
        display: "flex",
        gap: 6,
        alignItems: "center",
        flexWrap: "wrap",
      }}
    >
      <span id={textId}>{text}</span>
      {onReload && reloadLabel && (
        <button
          ref={reloadRef}
          type="button"
          onMouseDown={(e) => e.preventDefault()}
          onClick={onReload}
          style={{ border: "none", background: "none", color: purple[6], cursor: "pointer", fontWeight: 600, padding: 0, whiteSpace: "nowrap" }}
        >
          {reloadLabel}
        </button>
      )}
    </div>
  );
}
