import { SegmentedControl } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { useCanWrite } from '../../../auth/useCanWrite'
import { useAdministeredDealership } from '../../../shared/useAdministeredDealership'
import { useSearchParamsPatch } from '../../../shared/useSearchParamsPatch'
import { AbsenceCategoriesSection } from '../components/workingTime/AbsenceCategoriesSection'
import { BreaksSection } from '../components/workingTime/BreaksSection'
import { TemplatesSection } from '../components/workingTime/TemplatesSection'

const SECTIONS = { breaks: BreaksSection, templates: TemplatesSection, categories: AbsenceCategoriesSection }
type ListName = keyof typeof SECTIONS
const isList = (value: string | null): value is ListName => value !== null && Object.hasOwn(SECTIONS, value)

/**
 * Verwaltung › Betrieb › Arbeitszeit (KAN-1872, KAN-1873; PRD Time & Absence, FR-Z-08, FR-Z-13 and
 * FR-Z-15; Z.08, Z.09): the fixed breaks, the pattern templates and the absence categories of the
 * Betrieb, one list at a time, which one in the URL (`?list=templates`, `?list=categories`). The Betriebs-Admin's and staff's (matrix row `worktime_settings`). A person's
 * own pattern is entered on the user.
 */
export function WorkingTimePage() {
  const { t } = useTranslation()
  const { dealershipId } = useAdministeredDealership()
  const canWrite = useCanWrite('worktime_settings')
  const [searchParams, patchUrl] = useSearchParamsPatch()
  const asked = searchParams.get('list')
  const list = isList(asked) ? asked : 'breaks'
  const Section = SECTIONS[list]
  return (
    <Section
      dealershipId={dealershipId}
      canWrite={canWrite}
      switcher={
        <SegmentedControl
          aria-label={t('workingTime.listLabel')}
          value={list}
          // The sort is the templates grid's own.
          onChange={(value) => patchUrl({ list: value === 'breaks' ? null : value, sort: null })}
          data={[
            { value: 'breaks', label: t('workingTime.breaks.title') },
            { value: 'templates', label: t('workingTime.templates.title') },
            { value: 'categories', label: t('workingTime.categories.title') },
          ]}
        />
      }
    />
  )
}
