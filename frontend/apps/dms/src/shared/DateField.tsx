import { DateInput, TimeInput, type DateInputProps, type TimeInputProps } from '@nexotec/ui-kit'
import { useDateInputLabels, useTimeInputLabels } from '../hooks/useDateInputLabels'

/**
 * KAN-1045: every date and time a user enters goes through these two, never through the browser's
 * own `type="date"`, `"time"` or `"datetime-local"`, which draws in the browser's language
 * (`src/architecture/no-native-date-field.test.ts`). `onChange` gets the string, not an event:
 * `YYYY-MM-DD` or `HH:mm`, `''` when emptied, once the field is left or on Enter. A form with a
 * footer of its own calls the kit's `focusRefusedEntry` first in its submit.
 */
export function DateField(props: Omit<DateInputProps, 'labels'>) {
  return <DateInput {...props} labels={useDateInputLabels()} />
}

export function TimeField(props: Omit<TimeInputProps, 'labels'>) {
  return <TimeInput {...props} labels={useTimeInputLabels()} />
}
