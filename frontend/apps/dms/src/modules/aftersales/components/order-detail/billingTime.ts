import { decimal } from '../../serviceOrderOptions'

type Translate = (key: string, options?: Record<string, unknown>) => string

/**
 * A time to bill (KAN-816), given in minutes with up to two decimals, as the workshop reads a
 * time: «1 h 05 min», «37.5 min» — in the UI language, never rounded away (the time shown is
 * the time billed).
 */
export function formatBillMinutes(t: Translate, minutes: string | number | null | undefined): string {
  const total = Math.round(decimal(minutes) * 100) / 100
  const hours = Math.floor(total / 60)
  const rest = Math.round((total - hours * 60) * 100) / 100
  const shown = Number.isInteger(rest) && hours > 0 ? String(rest).padStart(2, '0') : String(rest)
  return hours === 0
    ? t('workshop.duration.minutes', { minutes: shown })
    : t('workshop.duration.hoursMinutes', { hours, minutes: shown })
}
