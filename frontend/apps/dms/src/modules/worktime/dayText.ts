import { formatDateOnly, isoWeekday, weekdayName } from '../../shared/format'

// Its own file: the stamp is start-up code and must not bring the absences' texts with it (`chunk-groups.test.ts`).
/** «Do 06.05.2027», or «Do 06.05.» without the year. */
export function dayText(day: string, locale: string, withYear = true): string {
  const date = formatDateOnly(day, locale)
  return `${weekdayName(isoWeekday(day), locale)} ${withYear ? date : date.slice(0, 6)}`
}
