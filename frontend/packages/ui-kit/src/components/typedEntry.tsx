import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { flushSync } from "react-dom";
import { isValidIsoDay } from "../datagrid/filterPredicate";

/** «31.12.2026», «1.2.2026», the same with `,` `/` `-` (a phone's number pad has no `.` in every
 * region), or eight digits. The year in full: «26» could be 1926 as well. */
export function readTypedDay(text: string): string | null {
  const typed = text.trim();
  if (typed === "") return "";
  const parts = /^(\d{1,2})\s*[.,/-]\s*(\d{1,2})\s*[.,/-]\s*([1-9]\d{3})$/.exec(typed) ?? /^(\d{2})(\d{2})([1-9]\d{3})$/.exec(typed);
  if (!parts) return null;
  const iso = `${parts[3]}-${parts[2].padStart(2, "0")}-${parts[1].padStart(2, "0")}`;
  return isValidIsoDay(iso) ? iso : null;
}

/** `YYYY-MM-DD` as every language of the app writes it in Switzerland: dd.MM.yyyy. */
export function showIsoDay(iso: string): string {
  return iso.split("-").reverse().join(".");
}

/** «08:30», «8:30», «8.30», «8,30», «8h30», or three to four digits. Midnight is 00:00, never 24:00. */
export function readTypedTime(text: string): string | null {
  const typed = text.trim();
  if (typed === "") return "";
  const parts = /^(\d{1,2})[:.,hH]?(\d{2})$/.exec(typed);
  if (!parts || Number(parts[1]) > 23 || Number(parts[2]) > 59) return null;
  return `${parts[1].padStart(2, "0")}:${parts[2]}`;
}

interface Draft {
  text: string;
  /** The value the text was typed over: another value from outside replaces the text. */
  over: string;
  refused: boolean;
  /** Refused by a mouse press beside the field: its sentence waits until the button is let go. */
  waits?: boolean;
}

export interface TypedEntryOptions {
  value: string;
  onChange: (value: string) => void;
  read: (text: string) => string | null;
  show: (value: string) => string;
  /** The sentence for a text that cannot be read. */
  invalid: string;
  /** Told while typing, whenever the text reads as a value. */
  onReadable?: (value: string) => void;
}

/**
 * What the date and the time field share (KAN-1045): the text is the user's until Enter or leaving
 * the field; then it is read. A value goes to the caller once, while typing when the caller asks for
 * it (`onReadable`); a text that cannot be read stays where it is, refused, and nothing goes out.
 * The press on a form's button that leaves the field refuses the text too: the sentence, a new line
 * above that button, comes once the press is over, or it moves the button and the browser sends no
 * click (`e2e-layout/bookWorkFirstClick.layout.ts`).
 */
export function useTypedEntry({ value, onChange, read, show, invalid, onReadable }: TypedEntryOptions) {
  const [draft, setDraft] = useState<Draft | null>(null);
  // Enter and the blur it can cause may both commit before the next render.
  const latest = useRef<Draft | null>(null);
  const update = (next: Draft | null) => {
    latest.current = next;
    setDraft(next);
  };
  const shown = draft !== null && draft.over === value ? draft : null;

  const pressed = useRef(false);
  const typing = shown !== null;
  useEffect(() => {
    if (!typing) return;
    let after: number | undefined;
    const press = (event: MouseEvent) => {
      pressed.current = event.button === 0;
    };
    const release = () => {
      // The click follows the release in the same task, so the sentence comes after it.
      after = window.setTimeout(() => {
        pressed.current = false;
        if (latest.current?.waits) update({ ...latest.current, waits: false });
      });
    };
    // A press that becomes a drag ends without a `mouseup`.
    const ends = ["mouseup", "dragend"] as const;
    window.addEventListener("mousedown", press, true);
    for (const end of ends) window.addEventListener(end, release, true);
    return () => {
      window.clearTimeout(after);
      pressed.current = false;
      window.removeEventListener("mousedown", press, true);
      for (const end of ends) window.removeEventListener(end, release, true);
    };
  }, [typing]);

  const type = (text: string) => {
    const readable = onReadable ? read(text) : null;
    update({ text, over: readable ?? value, refused: false });
    if (readable !== null && readable !== value) onReadable?.(readable);
  };

  /** Takes the typed text. False: it was refused. */
  const commit = (): boolean => {
    const typed = latest.current;
    if (typed === null || typed.over !== value) return true;
    const next = read(typed.text);
    if (next === null) {
      // Refused before: its sentence stands already and stays, also under this press.
      if (!typed.refused) update({ ...typed, refused: true, waits: pressed.current });
      return false;
    }
    update(null);
    if (next !== value) onChange(next);
    return true;
  };

  const set = (next: string) => {
    update(null);
    if (next !== value) onChange(next);
  };

  /** Enter in the field. True when the key ends here: the text was refused, or the key was ⌘↵. */
  const enter = (event: KeyboardEvent<HTMLElement>): boolean => {
    if (event.key !== "Enter" || event.nativeEvent.isComposing) return false;
    if ((event.metaKey || event.ctrlKey) && latest.current?.over === value) {
      // ⌘↵ submits the form, and the form's handler was made before this value was in: hand the
      // value over, let the form render with it, then press the key again.
      const field = event.target as HTMLElement;
      event.preventDefault();
      event.stopPropagation();
      let taken = false;
      flushSync(() => {
        taken = commit();
      });
      if (taken && !event.repeat) {
        const { key, metaKey, ctrlKey } = event;
        field.dispatchEvent(new window.KeyboardEvent("keydown", { key, metaKey, ctrlKey, bubbles: true, cancelable: true }));
      }
      return true;
    }
    if (commit()) return false;
    event.preventDefault();
    event.stopPropagation();
    return true;
  };

  const refused = shown?.refused ?? false;
  return {
    type,
    commit,
    set,
    enter,
    /** For the input: its text, its error, and the marks `focusRefusedEntry` and `hasOpenEntry`
     * look for. */
    field: (error: ReactNode) => ({
      value: shown?.text ?? show(value),
      error: refused && !shown?.waits ? <span role="alert">{invalid}</span> : error,
      "data-refused-entry": refused || undefined,
      "data-open-entry": (shown !== null && read(shown.text) !== value) || undefined,
    }),
  };
}
