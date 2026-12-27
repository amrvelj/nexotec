import { useTranslation } from 'react-i18next'
import { useSetupChecklist } from '../../hooks/useSetupChecklist'
import { useStatusPage } from '../../../../shared/useStatusPage'
import { advancedSectionAt, type AdvancedSectionId } from '../../../../shared/administrationMenus'
import { checklistLinkPath } from '../../../../shared/settingScreens'
import { checklistItemTitle } from '../../../../shared/checklistItem'
import { statusItemText } from '../../statusItemText'

/** Status sentences shown on one card; more are counted. */
const SENTENCES_SHOWN = 2

export interface AdvancedOverview {
  /** The sections something is still open in, each with the sentences saying what. */
  open: ReadonlyMap<AdvancedSectionId, string[]>
  /** The setup checklist's progress, once read. */
  progress?: { done: number; total: number }
  /** One of the two sources could not be read: a missing badge then says nothing. */
  incomplete: boolean
}

/**
 * What is still open in the sections of «Erweitert» (KAN-910 criterion 22): derived from the
 * setup checklist and the status page, nothing set by hand. Both name the screen an item is
 * fixed on; an item counts for the section that screen is. One fixed on another screen of
 * «Verwaltung» (a location's opening hours) belongs to no card.
 */
export function useAdvancedOverview(dealershipId: string): AdvancedOverview {
  const { t } = useTranslation()
  const checklist = useSetupChecklist(dealershipId)
  const status = useStatusPage(dealershipId, true)

  const titles = new Map<AdvancedSectionId, string[]>()
  for (const item of checklist.data?.items ?? []) {
    const section = item.complete ? undefined : advancedSectionAt(checklistLinkPath(item.link))
    if (section) titles.set(section.id, [...(titles.get(section.id) ?? []), checklistItemTitle(t, item.code)])
  }
  const warnings = new Map<AdvancedSectionId, string[]>()
  for (const item of status.data?.items ?? []) {
    const section = item.state === 'ok' || !item.link ? undefined : advancedSectionAt(item.link)
    if (section) warnings.set(section.id, [...(warnings.get(section.id) ?? []), statusItemText(t, item)])
  }

  const open = new Map<AdvancedSectionId, string[]>()
  for (const id of new Set([...titles.keys(), ...warnings.keys()])) {
    const missing = titles.get(id)
    const sentences = warnings.get(id) ?? []
    const more = sentences.length - SENTENCES_SHOWN
    open.set(id, [
      ...(missing ? [t('advanced.openItems', { items: missing.join(', ') })] : []),
      ...sentences.slice(0, SENTENCES_SHOWN),
      ...(more > 0 ? [t('advanced.moreOpen', { count: more })] : []),
    ])
  }

  const items = checklist.data?.items
  return {
    open,
    progress: items && { done: items.filter((item) => item.complete).length, total: items.length },
    incomplete: checklist.isError || status.isError,
  }
}
