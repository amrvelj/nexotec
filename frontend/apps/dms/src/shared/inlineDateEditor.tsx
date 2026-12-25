import type { EditorRenderProps } from '@nexotec/ui-kit'
import { DateField } from './DateField'

/**
 * The editor an inline date field opens: the same date field every form uses
 * (KAN-1045; KAN-1314: the vehicle page's «Erstinverkehrsetzung» opened a plain
 * text box that refused «15.03.2021»).
 *
 * Staged into the draft; Enter or leaving the field commits, as the kit's text
 * editor does. A pick in the calendar is staged too: the editor stays open until
 * the field is left.
 */
export function inlineDateEditor(label: string, { max }: { max?: string } = {}) {
  return function InlineDateEditor({ value, onChange, onKeyDown, onBlur, autoFocus }: EditorRenderProps) {
    return (
      <DateField
        size="xs"
        w={150}
        aria-label={label}
        value={value}
        max={max}
        autoFocus={autoFocus}
        onChange={onChange}
        onKeyDown={onKeyDown}
        onBlur={onBlur}
      />
    )
  }
}
