import { fireEvent } from '@testing-library/react'

/** `2027-01-15` as a person types it: «15.01.2027». */
export const typedDay = (iso: string) => iso.split('-').reverse().join('.')

/** Types a day or a time into a date or time field and leaves the field, which hands it on
 * (KAN-1045): nothing reaches the form while the user is still typing. */
export function enterDate(field: HTMLElement, iso: string) {
  fireEvent.change(field, { target: { value: typedDay(iso) } })
  fireEvent.blur(field)
}

export function enterTime(field: HTMLElement, time: string) {
  fireEvent.change(field, { target: { value: time } })
  fireEvent.blur(field)
}
