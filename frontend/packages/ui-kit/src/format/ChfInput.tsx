import { Component, useRef, useState, type ReactNode } from "react";
import type { EditorRenderProps } from "../detail/InlineEditField";
import { NumberInput, type NumberInputProps } from "./NumberInput";
import { formatCurrencyChf } from "./swissNumber";

// KAN-168, ADR-076: every CHF amount reads `CHF 12'500.00`, inputs included
// (Anto, 2026-10-06). This is the one CHF input; the display formatter beside
// it (`formatCurrencyChf`, swissNumber.ts) is the one CHF output. Both group
// with the ASCII apostrophe and use a period decimal, in all four languages —
// no locale parameter, exactly like the printed documents.
//
// While the field has focus it shows the grouping but not the padding
// (`CHF 12'500` as you type `12500`), so the caret never fights two forced
// zeros; on blur it fixes two decimals (`CHF 12'500.00`).
//
// What it emits is unchanged from a bare NumberInput: a plain number (or ''
// for an empty field), never the formatted text — so no request body
// changes. A caller holding a decimal string (an API DECIMAL, an inline
// editor's draft) may pass it as `value`; it is read as the number it
// spells, and the caller turns the emitted number back into a string.
//
// A pasted amount is read in any notation that allows one figure, else refused in
// words (KAN-1718): the kit's NumberInput below, `pastedFigure.ts`.
//
// Never for a quantity, a percentage, months or kilometres — those stay
// NumberInputs (apps/dms/src/architecture/no-bare-money-number-input.test.ts
// names every one).

export const CHF_INPUT_PREFIX = "CHF ";
/** What else a Swiss text calls the franc: a pasted «Fr. 12'500.–» is an amount for this field. */
const FRANCS = ["Fr.", "Fr", "SFr.", "SFr"];

export type ChfInputProps = Omit<
  NumberInputProps,
  "prefix" | "suffix" | "thousandSeparator" | "decimalSeparator" | "decimalScale" | "fixedDecimalScale" | "allowDecimal" | "pasteUnits" | "showBound"
>;

function asNumber(value: NumberInputProps["value"]): NumberInputProps["value"] {
  if (typeof value !== "string" || value.trim() === "") return value;
  const parsed = Number(value);
  return Number.isNaN(parsed) ? value : parsed;
}

interface KeepsWholeSelectionProps {
  input: () => HTMLInputElement | null;
  children: ReactNode;
}

/**
 * A field whose whole text is selected stays wholly selected when its text is rewritten: the browser
 * drops the selection then, and the figure typed next was appended to the old one («7000» over 6500
 * became 65'007'000). Two things rewrite it — the fixed decimals going as the field is reached with
 * Tab (KAN-1376), and a new figure from the server (KAN-1652). While something is typed the text is
 * not wholly selected, so nothing is taken up. A class, because only `getSnapshotBeforeUpdate` sees
 * the field as it stands before the new text is written into it.
 */
class KeepsWholeSelection extends Component<KeepsWholeSelectionProps> {
  getSnapshotBeforeUpdate(): boolean {
    const input = this.props.input();
    // Another field's selection is none of this one's: `select()` would take the focus from it.
    if (!input || document.activeElement !== input || input.value === "") return false;
    return input.selectionStart === 0 && input.selectionEnd === input.value.length;
  }

  private again: number | undefined;

  componentDidUpdate(_props: KeepsWholeSelectionProps, _state: unknown, whollySelected: boolean) {
    const input = this.props.input();
    if (!whollySelected || !input || (input.selectionStart === 0 && input.selectionEnd === input.value.length)) return;
    input.select();
    // react-number-format puts its own caret into the new text, now and once more in a timer it has
    // just set; this one runs after it.
    const text = input.value;
    window.clearTimeout(this.again);
    this.again = window.setTimeout(() => {
      if (document.activeElement === input && input.value === text) input.select();
    });
  }

  componentWillUnmount() {
    window.clearTimeout(this.again);
  }

  render() {
    return this.props.children;
  }
}

export function ChfInput({ value, defaultValue, onFocusCapture, onBlurCapture, ...props }: ChfInputProps) {
  // Focus is tracked in the capture phase and seeded from autoFocus:
  // react-number-format delays its own onFocus with a timer that React
  // StrictMode's mount cleanup cancels, so an autofocused field (the inline
  // editor) would otherwise never learn it has focus — it then kept the
  // fixed decimals and dropped a digit typed at the end (found in the review of PR 213).
  const [focused, setFocused] = useState(Boolean(props.autoFocus));
  const input = useRef<HTMLInputElement | null>(null);
  return (
    <KeepsWholeSelection input={() => input.current}>
      <NumberInput
        {...props}
        ref={input}
        value={asNumber(value)}
        defaultValue={asNumber(defaultValue)}
        prefix={CHF_INPUT_PREFIX}
        pasteUnits={FRANCS}
        thousandSeparator="'"
        decimalSeparator="."
        decimalScale={2}
        fixedDecimalScale={!focused}
        showBound={formatCurrencyChf}
        onFocusCapture={(event) => {
          setFocused(true);
          onFocusCapture?.(event);
        }}
        // In the capture phase as well: a figure outside its bounds ends the blur in the field (KAN-1714).
        onBlurCapture={(event) => {
          // A switch to another tab or window fires blur too, but the field stays the active element: its
          // text stands as it is, so the selection is still there on the return.
          if (document.activeElement !== event.currentTarget) setFocused(false);
          onBlurCapture?.(event);
        }}
      />
    </KeepsWholeSelection>
  );
}

/**
 * The `renderEditor` for an InlineEditField holding a CHF amount. The editor
 * exists only while it has focus, so it shows the grouping, never the API's
 * raw `42500.00` (`CHF 42'500` as it opens; `CHF 41'900.5` for 41900.50) —
 * the two fixed decimals are the display value's, `formatCurrencyChf`, once
 * the edit ends. The draft stays a decimal string (`"12500"` after typing
 * 12500; untouched, the API's own `"42500.00"`), so `onSave` receives what it
 * received from a plain text editor.
 */
export function chfInlineEditor(props: Partial<ChfInputProps> = {}): (editor: EditorRenderProps) => ReactNode {
  return function ChfInlineEditor({ value, onChange, onKeyDown, onBlur, autoFocus }: EditorRenderProps) {
    return (
      <ChfInput
        size="xs"
        {...props}
        value={value}
        autoFocus={autoFocus}
        onChange={(next) => onChange(next === "" ? "" : String(next))}
        onKeyDown={onKeyDown}
        onBlur={() => onBlur()}
      />
    );
  };
}
