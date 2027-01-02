import type { WorktimePersonPatternsRead } from '../../api/types'
import { isoWeekday } from '../../shared/format'

const DAY = 86_400_000

/** When the person's work ends on `day` («17:00») by the pattern in force; '' when it is no working day or
 * no hours are known. A proposal for the field, no more: the server counts by its own reading. */
export function workEndOn(patterns: WorktimePersonPatternsRead | undefined, day: string): string {
  const pattern = patterns?.current
  if (!pattern) return ''
  const weeks = Math.floor((Date.parse(day) - Date.parse(pattern.weekOneStartsOn)) / (7 * DAY))
  const week = pattern.twoWeeks ? (weeks % 2) + 1 : 1
  const hours = pattern.days.find((entry) => (entry.week ?? 1) === week && entry.weekday === isoWeekday(day))
  return (hours?.secondEndsAt ?? hours?.endsAt ?? '').slice(0, 5)
}
