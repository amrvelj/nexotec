import { radius, slate, type EditorRenderProps } from '@nexotec/ui-kit'

/**
 * The editor an inline date field opens: the same date field the configurator,
 * the car page's purchase and the contact's dates use (the browser's date input,
 * which takes the date as the user's locale writes it and hands back
 * `YYYY-MM-DD`). KAN-1314: the vehicle page's «Erstinverkehrsetzung» opened a
 * plain text box that refused «15.03.2021».
 *
 * Staged into the draft; Enter or blur commits, as the kit's text editor does.
 * Committing on every change event fired a save with '' mid-typing and one save
 * per intermediate valid date while the user was still picking.
 */
export function inlineDateEditor(label: string) {
  return function InlineDateEditor({ value, onChange, onKeyDown, onBlur, autoFocus }: EditorRenderProps) {
    return (
      <input
        type="date"
        aria-label={label}
        value={value}
        autoFocus={autoFocus}
        onChange={(e) => onChange(e.currentTarget.value)}
        onKeyDown={onKeyDown}
        onBlur={onBlur}
        style={{ font: 'inherit', border: `1px solid ${slate[3]}`, borderRadius: radius.sm, padding: '2px 6px' }}
      />
    )
  }
}
