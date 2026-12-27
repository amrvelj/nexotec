import { createContext, useContext, useState, type KeyboardEvent, type ReactNode, type Ref } from "react";
import { NumberInput as MantineNumberInput, type NumberInputProps as MantineNumberInputProps } from "@mantine/core";
import { formatNumber } from "../format/swissNumber";
import { usePressUnderWay } from "./pressUnderWay";

// KAN-1714 — the one number field of the app and the kit (`ChfInput` is built on it). Mantine's own moves
// a figure outside `min`/`max` to the bound as the field is left, and a refused «-» or a «.» made of «0.»
// goes the same way: another figure than the typed one, without a word. Here the figure stays as typed
// and is refused at the field, as a date it cannot read is (KAN-1045): the sentence names the bounds, and
// whatever asks `focusRefusedEntry` before it sends (`FormDialog`, `Wizard`, the submit shortcut, a form
// with a footer of its own) sends nothing. `apps/dms/src/architecture/number-fields-refuse-outside-their-bounds.test.ts`
// keeps Mantine's own out.

type Entry = number | string;

export interface NumberBounds {
  /** As the user reads it in the field: «CHF 0.00», «0.01». */
  min?: string;
  /** The same, with the field's unit: «120 Minuten». */
  max?: string;
}

const BoundsMessage = createContext<(bounds: NumberBounds) => string>(({ min, max }) =>
  min !== undefined && max !== undefined ? `${min}–${max}` : min !== undefined ? `≥ ${min}` : `≤ ${max}`,
);

/** What a number field says of a figure outside its bounds, in the UI language. The app mounts it once;
 * the kit ships no wording, and without it only the bounds stand there. */
export function NumberBoundsMessage({ message, children }: { message: (bounds: NumberBounds) => string; children: ReactNode }) {
  return <BoundsMessage.Provider value={message}>{children}</BoundsMessage.Provider>;
}

/** `allowNegative` is not taken: it drops the sign of «-5», which then reads 5. A field that takes no
 * negative figure has `min={0}`. */
export type NumberInputProps = Omit<MantineNumberInputProps, "clampBehavior" | "allowNegative" | "trimLeadingZeroesOnBlur"> & {
  ref?: Ref<HTMLInputElement>;
  /** A bound as the user reads it; `ChfInput`'s is an amount. */
  showBound?: (bound: number) => string;
};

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

export function NumberInput({
  value,
  defaultValue,
  onChange,
  onBlur,
  onKeyDown,
  onInvalid,
  error,
  min,
  max,
  suffix,
  showBound = formatNumber,
  ...props
}: NumberInputProps) {
  const [own, setOwn] = useState<Entry>(defaultValue ?? "");
  const entry = value ?? own;
  const message = useContext(BoundsMessage);
  const [judged, setJudged] = useState<Judged | null>(null);

  const locked = Boolean(props.disabled || props.readOnly);
  const outside = !locked && isOutside(entry, min, max);
  const touched = judged !== null && Number(judged.entry) === Number(entry) ? judged.state : null;
  const refused = outside ? touched : null;
  // The sentence is a new line: under a press on a button below it would move that button away.
  const pressed = usePressUnderWay(outside, () => setJudged((now) => (now?.state === "waits" ? { ...now, state: "said" } : now)));
  const say = () => setJudged({ entry, state: "said" });

  const change = (next: Entry) => {
    setOwn(next);
    setJudged({ entry: next, state: "typed" });
    onChange?.(next);
  };

  const bound = (figure: number | undefined, unit = "") => (figure === undefined ? undefined : `${showBound(figure)}${unit}`);
  return (
    <MantineNumberInput
      {...props}
      value={entry}
      min={min}
      max={max}
      suffix={suffix}
      clampBehavior="none"
      trimLeadingZeroesOnBlur={false}
      onChange={change}
      onBlur={(event) => {
        if (outside) {
          // Refused before, its sentence stands and stays. The blur ends here, as a refused date's does
          // (DateInput): an inline editor saves on it.
          if (refused !== "said") setJudged({ entry, state: pressed.current ? "waits" : "said" });
          event.stopPropagation();
          return;
        }
        // Only what was typed: a decimal string of the caller's («0.50») is not a change of the user's.
        const tidy = touched ? tidied(entry) : entry;
        if (tidy !== entry) change(tidy);
        onBlur?.(event);
      }}
      onKeyDown={(event: KeyboardEvent<HTMLInputElement>) => {
        if (event.key === "Enter" && outside) {
          // Enter submits a form or an inline editor (⌘↵ too): refused here, it submits nothing.
          event.preventDefault();
          event.stopPropagation();
          say();
          return;
        }
        onKeyDown?.(event);
      }}
      onInvalid={(event) => {
        // `focusRefusedEntry`: a submit came while the field still had the focus (a tap on a phone).
        if (outside) say();
        onInvalid?.(event);
      }}
      error={
        refused === "said" ? (
          <span role="alert">{message({ min: bound(min, max === undefined ? suffix : ""), max: bound(max, suffix) })}</span>
        ) : (
          error
        )
      }
      {...(refused ? { "data-refused-entry": true } : {})}
    />
  );
}
