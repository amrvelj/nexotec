import { createContext, useContext, useEffect, useRef, useState, type ReactNode, type Ref } from "react";
import { NumberInput as MantineNumberInput, type NumberInputProps as MantineNumberInputProps } from "@mantine/core";
import { readPastedFigure, type PasteRefusal } from "./pastedFigure";

export interface NumberInputProps extends MantineNumberInputProps {
  /** Units a pasted figure may carry besides the field's own `prefix` and `suffix` («15'000 km»). */
  pasteUnits?: readonly string[];
  ref?: Ref<HTMLInputElement>;
}

const PasteRefusalWords = createContext<((refusal: PasteRefusal) => string) | null>(null);

/** What a number field says when it does not take a pasted text: the app's words, in the UI language.
 * Mounted once, above every form; the kit ships no string of its own. */
export function PasteRefusalText({ say, children }: { say: (refusal: PasteRefusal) => string; children: ReactNode }) {
  return <PasteRefusalWords.Provider value={say}>{children}</PasteRefusalWords.Provider>;
}

interface Field {
  prefix: string;
  suffix: string;
  units: readonly string[];
  negative: boolean;
  decimals: boolean;
}

/**
 * The text of the field once `pasted` stands in for its selection, or why it does not go in. Null: the
 * library takes it as it takes typing, which is right for digits alone.
 */
function pasteInto(input: HTMLInputElement, pasted: string, { prefix, suffix, units, negative, decimals }: Field): { text: string; caret: number } | { refused: PasteRefusal } | null {
  if (/^\d+$/.test(pasted)) return null;
  const { value } = input;
  const minus = value.startsWith("-") ? 1 : 0;
  const from = value.startsWith(prefix, minus) ? minus + prefix.length : minus;
  const to = value.endsWith(suffix) ? value.length - suffix.length : value.length;
  const start = input.selectionStart ?? 0;
  const end = input.selectionEnd ?? value.length;
  // What stays of the field's own figure, whose notation is known: `'` groups, the point is the point.
  const before = (start > 0 && minus ? "-" : "") + value.slice(from, Math.max(from, Math.min(start, to))).replaceAll("'", "");
  const after = value.slice(Math.max(from, Math.min(end, to)), to).replaceAll("'", "");

  const signs = [prefix, suffix, ...units];
  const own = before + after;
  // Beside a point of its own the field takes whole figures only.
  const read = own.includes(".") ? readPastedFigure(pasted, signs) : readPastedFigure(before + pasted.trim() + after, signs);
  if ("refused" in read) return read;
  // A text that allows two figures by itself still does beside other digits: «12,500» behind «6500» would
  // read 650012.500 only because «650012» is no group of three.
  const alone = readPastedFigure(pasted, signs);
  if ("refused" in alone && alone.refused.reason === "twoReadings") return alone;
  if (own.includes(".") && !/^\d+$/.test(read.figure)) return { refused: { reason: "noFigure" } };
  let figure = own.includes(".") ? before + read.figure + after : read.figure;

  if (figure.startsWith("-") && !negative) return { refused: { reason: "negative" } };
  if (!decimals && figure.includes(".")) {
    if (/\.\d*[1-9]/.test(figure)) return { refused: { reason: "fraction" } };
    figure = figure.replace(/\..*$/, "");
  }
  const sign = figure.startsWith("-") ? "-" : "";
  const text = sign + prefix + figure.slice(sign.length) + suffix;
  return { text, caret: text.length - suffix.length - after.length };
}

/** Writes `text` as if it had been typed: the library formats it, and the form hears of it. */
function enter(input: HTMLInputElement, text: string, caret: number) {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, text);
  input.setSelectionRange(caret, caret);
  input.dispatchEvent(new Event("input", { bubbles: true }));
}

/**
 * The one number field (KAN-1718): Mantine's, reading a pasted text for the figure it stands for. The
 * library behind it takes a comma for the point only where one character is typed, and drops it from a
 * pasted text. A text that allows two figures, or none, is refused: the field keeps what it had, says
 * why, and counts as a refused entry (`focusRefusedEntry`) until another figure is entered.
 *
 * An amount is `ChfInput`, built on this. `architecture/number-inputs-are-the-kits.test.ts` keeps
 * Mantine's own out of the app and the kit.
 */
export function NumberInput({ pasteUnits = [], ref, ...props }: NumberInputProps) {
  const input = useRef<HTMLInputElement | null>(null);
  const [refused, setRefused] = useState<{ reason: PasteRefusal; over: NumberInputProps["value"] } | null>(null);
  const field: Field = {
    prefix: props.prefix ?? "",
    suffix: props.suffix ?? "",
    units: pasteUnits,
    negative: props.allowNegative !== false,
    decimals: props.allowDecimal !== false && props.decimalScale !== 0,
  };
  const latest = useRef({ field, value: props.value });
  useEffect(() => {
    latest.current = { field, value: props.value };
  });

  // The browser's own event, because React's `onBeforeInput` is another one. It comes for a paste, a
  // text dragged in and a phone keyboard's suggestion alike, with the selection still as it was.
  useEffect(() => {
    const element = input.current;
    if (!element) return;
    const onBeforeInput = (event: InputEvent) => {
      // One character at a time is typing; a text still being composed cannot be held back.
      if (!event.inputType.startsWith("insert") || !event.cancelable) return;
      const inserted = event.data ?? event.dataTransfer?.getData("text/plain") ?? "";
      if (inserted.trim().length < 2) return;
      const pasted = pasteInto(element, inserted, latest.current.field);
      if (pasted === null) return;
      event.preventDefault();
      if ("refused" in pasted) setRefused({ reason: pasted.refused, over: latest.current.value });
      else enter(element, pasted.text, pasted.caret);
    };
    element.addEventListener("beforeinput", onBeforeInput);
    return () => element.removeEventListener("beforeinput", onBeforeInput);
  }, []);

  const say = useContext(PasteRefusalWords);
  // Another figure, typed or from outside, answers the refusal.
  const standing = refused !== null && Object.is(refused.over, props.value) ? refused : null;
  return (
    <MantineNumberInput
      {...props}
      ref={(node) => {
        input.current = node;
        if (typeof ref === "function") ref(node);
        else if (ref) ref.current = node;
      }}
      error={standing ? say ? <span role="alert">{say(standing.reason)}</span> : true : props.error}
      data-refused-entry={standing ? true : (props as { "data-refused-entry"?: boolean })["data-refused-entry"]}
      onInput={(event) => {
        setRefused(null);
        props.onInput?.(event);
      }}
      onKeyDown={(event) => {
        // Enter submits a form or saves an inline edit: with the old figure, which nobody meant.
        if (standing && event.key === "Enter") {
          event.preventDefault();
          event.stopPropagation();
          return;
        }
        props.onKeyDown?.(event);
      }}
    />
  );
}
