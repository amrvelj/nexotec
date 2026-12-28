import { createContext, useContext, useEffect, useRef, useState, type KeyboardEvent, type ReactNode, type Ref } from "react";
import { NumberInput as MantineNumberInput, type NumberInputProps as MantineNumberInputProps } from "@mantine/core";
import { usePressUnderWay } from "../components/pressUnderWay";
import { readPastedFigure, type PasteRefusal } from "./pastedFigure";
import { formatNumber } from "./swissNumber";

/** Why a number field refuses what it was given: a pasted text, or a figure outside its bounds, which
 * are named as the user reads them in the field («CHF 0.00», «120 Minuten»). */
export type NumberRefusal = PasteRefusal | { reason: "outside"; min?: string; max?: string };

/** `allowNegative` is not taken: it drops the sign of a typed «-5», which then reads 5. A field that takes
 * nothing below zero has `min={0}`. */
export interface NumberInputProps extends Omit<MantineNumberInputProps, "clampBehavior" | "allowNegative" | "trimLeadingZeroesOnBlur"> {
  /** Units a pasted figure may carry besides the field's own `prefix` and `suffix` («15'000 km»). */
  pasteUnits?: readonly string[];
  /** A bound as the user reads it; `ChfInput`'s is an amount. */
  showBound?: (bound: number) => string;
  /** The field was left, also with a figure it refuses: `onBlur` does not hear of that one. */
  onLeft?: (field: HTMLInputElement) => void;
  ref?: Ref<HTMLInputElement>;
}

const RefusalWords = createContext<((refusal: NumberRefusal) => string) | null>(null);

/** What a number field says of what it refuses: the app's words, in the UI language. Mounted once, above
 * every form; the kit ships no string of its own. */
export function NumberRefusalText({ say, children }: { say: (refusal: NumberRefusal) => string; children: ReactNode }) {
  return <RefusalWords.Provider value={say}>{children}</RefusalWords.Provider>;
}

type Entry = number | string;

function isOutside(entry: Entry, min: number | undefined, max: number | undefined): boolean {
  const figure = typeof entry === "string" && entry.trim() === "" ? Number.NaN : Number(entry);
  return (min !== undefined && figure < min) || (max !== undefined && figure > max);
}

/** The entry once the field is left: «0.» is 0, «007» is 7. A beginning («-», «.») and more digits than a
 * number holds stay as they are. */
function tidied(entry: Entry): Entry {
  if (typeof entry !== "string" || entry.trim() === "") return entry;
  const figure = Number(entry);
  if (Number.isNaN(figure) || Math.abs(figure) > Number.MAX_SAFE_INTEGER) return entry;
  return figure === 0 ? 0 : figure; // never -0
}

interface Judged {
  /** The entry it is about: another one from outside is not judged. */
  entry: Entry;
  /** `typed`: still being typed, no word yet. `waits`: left by a mouse press that lasts. `said`: refused on screen. */
  state: "typed" | "waits" | "said";
}

interface Field {
  prefix: string;
  suffix: string;
  units: readonly string[];
  /** The most decimals the field takes; undefined for any number of them. */
  decimals: number | undefined;
}

/**
 * The text of the field once `pasted` stands in for its selection, or why it does not go in. Null: the
 * library takes it as it takes typing, which is right for digits alone.
 */
function pasteInto(input: HTMLInputElement, pasted: string, { prefix, suffix, units, decimals }: Field): { text: string; caret: number } | { refused: PasteRefusal } | null {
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

  const point = figure.indexOf(".");
  if (point >= 0 && decimals !== undefined && figure.length - point - 1 > decimals) {
    // The library would cut what is too many without a word: «0.125» became 0.12.
    const kept = point + 1 + decimals;
    if (/[1-9]/.test(figure.slice(kept))) return { refused: decimals === 0 ? { reason: "fraction" } : { reason: "tooFine", most: decimals } };
    figure = figure.slice(0, decimals === 0 ? point : kept);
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
 * The one number field: Mantine's, which shows and hands over what the user entered, or refuses it in words.
 *
 * KAN-1718: a pasted text is read for the figure it stands for. The library behind it takes a comma for the
 * point only where one character is typed, and drops it from a pasted text. A text that allows two figures,
 * or none, is refused: the field keeps what it had until another figure is entered.
 *
 * KAN-1714: a figure outside `min` and `max` stays as typed and is refused once the field is left, as a date
 * it cannot read is (KAN-1045). Mantine's own moves it to the bound, and makes «.» of «0.», without a word.
 *
 * Either counts as a refused entry: `FormDialog`, `Wizard`, the submit shortcut and every form that asks
 * `focusRefusedEntry` send nothing. An amount is `ChfInput`, built on this.
 * `architecture/number-inputs-are-the-kits.test.ts` keeps Mantine's own out of the app and the kit.
 */
export function NumberInput({
  pasteUnits = [],
  showBound = formatNumber,
  onLeft,
  ref,
  value,
  defaultValue,
  onChange,
  onInput,
  onBlur,
  onKeyDown,
  onInvalid,
  error,
  ...props
}: NumberInputProps) {
  const { min, max, prefix = "", suffix = "" } = props;
  const [own, setOwn] = useState<Entry>(defaultValue ?? "");
  const entry = value ?? own;

  const input = useRef<HTMLInputElement | null>(null);
  const [notTaken, setNotTaken] = useState<{ reason: PasteRefusal; over: Entry } | null>(null);
  const field: Field = { prefix, suffix, units: pasteUnits, decimals: props.allowDecimal === false ? 0 : props.decimalScale };
  const latest = useRef({ field, entry });
  useEffect(() => {
    latest.current = { field, entry };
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
      if ("refused" in pasted) setNotTaken({ reason: pasted.refused, over: latest.current.entry });
      else enter(element, pasted.text, pasted.caret);
    };
    element.addEventListener("beforeinput", onBeforeInput);
    return () => element.removeEventListener("beforeinput", onBeforeInput);
  }, []);
  // Another figure, typed or from outside, answers the refusal.
  const standing = notTaken !== null && Object.is(notTaken.over, entry) ? notTaken : null;

  const [judged, setJudged] = useState<Judged | null>(null);
  const outside = !props.disabled && !props.readOnly && isOutside(entry, min, max);
  const touched = judged !== null && Number(judged.entry) === Number(entry) ? judged.state : null;
  const refused = outside ? touched : null;
  // The sentence is a new line: under a press on a button below it would move that button away.
  const pressed = usePressUnderWay(outside, () => setJudged((now) => (now?.state === "waits" ? { ...now, state: "said" } : now)));
  const sayOutside = () => setJudged({ entry, state: "said" });

  const change = (next: Entry) => {
    setOwn(next);
    setJudged({ entry: next, state: "typed" });
    onChange?.(next);
  };

  const words = useContext(RefusalWords);
  const bound = (figure: number | undefined, unit: string) => (figure === undefined ? undefined : `${showBound(figure)}${unit}`);
  const refusal: NumberRefusal | null = standing
    ? standing.reason
    : refused === "said"
      ? { reason: "outside", min: bound(min, max === undefined ? suffix : ""), max: bound(max, suffix) }
      : null;
  return (
    <MantineNumberInput
      {...props}
      ref={(node) => {
        input.current = node;
        if (typeof ref === "function") ref(node);
        else if (ref) ref.current = node;
      }}
      value={entry}
      clampBehavior="none"
      trimLeadingZeroesOnBlur={false}
      error={refusal ? words ? <span role="alert">{words(refusal)}</span> : true : error}
      data-refused-entry={standing || refused ? true : (props as { "data-refused-entry"?: boolean })["data-refused-entry"]}
      onChange={change}
      onInput={(event) => {
        setNotTaken(null);
        onInput?.(event);
      }}
      onBlur={(event) => {
        onLeft?.(event.currentTarget);
        if (outside) {
          // Refused before, its sentence stands and stays. The blur ends here, as a refused date's does
          // (DateInput): an inline editor saves on it.
          if (refused !== "said") setJudged({ entry, state: pressed.current ? "waits" : "said" });
          event.stopPropagation();
          return;
        }
        // Only what was typed: a decimal string of the caller's («0.50») is not a change of the user's.
        const tidy = touched ? tidied(entry) : entry;
        // Nor is «12.5» of a draft that is text to become the number.
        if (String(tidy) !== String(entry)) change(tidy);
        onBlur?.(event);
      }}
      onKeyDown={(event: KeyboardEvent<HTMLInputElement>) => {
        // Enter submits a form or saves an inline edit: with the figure refused, or the one before it.
        if (event.key === "Enter" && (standing || outside)) {
          event.preventDefault();
          event.stopPropagation();
          if (!standing) sayOutside();
          return;
        }
        onKeyDown?.(event);
      }}
      onInvalid={(event) => {
        // `focusRefusedEntry`: a submit came while the field still had the focus (a tap on a phone).
        if (outside) sayOutside();
        onInvalid?.(event);
      }}
    />
  );
}
