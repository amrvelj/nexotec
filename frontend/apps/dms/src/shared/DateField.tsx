import { DateInput, TimeInput, type DateInputProps, type TimeInputProps } from '@nexotec/ui-kit'
import { useDateInputLabels, useTimeInputLabels } from '../hooks/useDateInputLabels'

interface DateFieldProps extends Omit<DateInputProps, 'labels' | 'onReadable'> {
  /** For a field whose `onChange` saves to the server: it hears of the day on Enter, on a pick or
   * once the field is left, never of every readable text on the way there. */
  onlyWhenLeft?: boolean
}

/**
 * KAN-1045: every date and time a user enters goes through these two, never through the browser's
 * own `type="date"`, `"time"` or `"datetime-local"`, which draws in the browser's language
 * (`src/architecture/no-native-date-field.test.ts`). `onChange` gets the string, not an event:
 * `YYYY-MM-DD` or `HH:mm`, `''` when emptied, while it is typed, as soon as it reads as one. A form
 * with a footer of its own calls the kit's `focusRefusedEntry` first in its submit.
 */
export function DateField({ onlyWhenLeft = false, ...props }: DateFieldProps) {
  return <DateInput {...props} onReadable={onlyWhenLeft ? undefined : props.onChange} labels={useDateInputLabels()} />
}

export function TimeField(props: Omit<TimeInputProps, 'labels' | 'onReadable'>) {
  return <TimeInput {...props} onReadable={props.onChange} labels={useTimeInputLabels()} />
}
