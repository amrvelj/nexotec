/**
 * What a number field (Mantine's `NumberInput`, the kit's `ChfInput`) holds while it is typed in: a
 * figure, or the text of one just begun («-», «.», «0.»). KAN-1652: a form's state keeps the entry as
 * the field hands it over (`onChange={setPrice}`) and reads the figure with `figureOf`. The two short
 * cuts lose it: emptied until it is a number, «0.5» becomes 5; read with `Number()`, «-» becomes NaN,
 * or the figure sent (`architecture/number-fields-keep-the-entry.test.ts` refuses both).
 */
export type NumberEntry = number | string

/**
 * The figure an entry stands for: '' for an empty field, else the number it reads as — NaN for a
 * beginning such as a lone «-». For a caller that says why the field holds none
 * (`useDebouncedNumberField`); any other asks `figureOf`.
 */
export function asFigure(entry: NumberEntry): number | '' {
  if (typeof entry === 'number') return entry
  return entry.trim() === '' ? '' : Number(entry)
}

/** The figure an entry stands for, never NaN: '' while the field is empty or holds only a beginning. */
export function figureOf(entry: NumberEntry): number | '' {
  const figure = asFigure(entry)
  return Number.isFinite(figure) ? figure : ''
}

/** Whether something is typed that is no figure: a lone «-» or «.». */
export function isBeginning(entry: NumberEntry): boolean {
  return asFigure(entry) !== '' && figureOf(entry) === ''
}

/**
 * The entry as text, exactly as it stands in the field: for an inline editor, whose draft is a string
 * (`EditorRenderProps`). Not a way to send it: a lone «-» stays «-», so the editor refuses it first
 * (`useOptionalNumberEntry`).
 */
export function entryText(entry: NumberEntry): string {
  return String(entry)
}
