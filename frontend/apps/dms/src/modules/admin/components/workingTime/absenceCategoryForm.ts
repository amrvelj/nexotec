import { category } from '@nexotec/ui-kit'
import type { AbsenceColour, WorktimeAbsenceCategoryRead, WorktimeAbsenceCategoryWrite } from '../../../../api/types'

/** The four switches of a category, in the order of the drawing (Z.09). */
export const CATEGORY_SWITCHES = ['countsAsWorkingTime', 'takesHolidayDays', 'needsApproval', 'visibleToAll'] as const
export type CategorySwitch = (typeof CATEGORY_SWITCHES)[number]

export const COLOURS = Object.keys(category) as AbsenceColour[]

/** What a PUT sends of a category as it stands: it replaces the whole of it. */
export const categoryAsSent = (row: WorktimeAbsenceCategoryRead): WorktimeAbsenceCategoryWrite => ({
  name: row.name,
  nameTranslations: row.nameTranslations,
  colour: row.colour,
  countsAsWorkingTime: row.countsAsWorkingTime,
  takesHolidayDays: row.takesHolidayDays,
  needsApproval: row.needsApproval,
  visibleToAll: row.visibleToAll,
  isActive: row.isActive,
  sortOrder: row.sortOrder,
})

export const LAST_PLACE = 9999

/** The place a new category gets: behind all others. */
export const nextPlace = (rows: readonly { sortOrder: number }[]) =>
  Math.min(LAST_PLACE, Math.max(0, ...rows.map((row) => row.sortOrder)) + 1)
