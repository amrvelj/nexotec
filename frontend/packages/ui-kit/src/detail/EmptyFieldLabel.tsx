import { slate } from "../tokens";

/**
 * § Detail Screens — an absent value reads as the italic, quiet «Not set»
 * (KAN-1123). The one look of an empty field: `InlineEditDisplay` draws it
 * for an empty editable value, and a read-only value (a stock car's VIN, a
 * spec sheet's field) draws it too, so no screen styles its own. The text is
 * the caller's, in the UI language (`.claude/rules/ui-i18n-kit.md`).
 */
export function EmptyFieldLabel({ children }: { children: string }) {
  return (
    <span data-empty-field="" style={{ fontStyle: "italic", color: slate[3] }}>
      {children}
    </span>
  );
}
