import { SegmentedControl } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { useCanWrite } from '../../../auth/useCanWrite'
import { useAdministeredDealership } from '../../../shared/useAdministeredDealership'
import { useSearchParamsPatch } from '../../../shared/useSearchParamsPatch'
import { BreaksSection } from '../components/workingTime/BreaksSection'
import { TemplatesSection } from '../components/workingTime/TemplatesSection'

/**
 * Verwaltung › Betrieb › Arbeitszeit (KAN-1872; PRD Time & Absence, FR-Z-08 and FR-Z-13, Z.08): the
 * fixed breaks and the pattern templates of the Betrieb, one list at a time, which one in the URL
 * (`?list=templates`). The Betriebs-Admin's and staff's (matrix row `worktime_settings`). A person's
 * own pattern is entered on the user.
 */
export function WorkingTimePage() {
  const { t } = useTranslation()
  const { dealershipId } = useAdministeredDealership()
  const canWrite = useCanWrite('worktime_settings')
  const [searchParams, patchUrl] = useSearchParamsPatch()
  const list = searchParams.get('list') === 'templates' ? 'templates' : 'breaks'
  const Section = list === 'templates' ? TemplatesSection : BreaksSection
  return (
    <Section
      dealershipId={dealershipId}
      canWrite={canWrite}
      switcher={
        <SegmentedControl
          aria-label={t('workingTime.listLabel')}
          value={list}
          // The sort is the templates grid's own.
          onChange={(value) => patchUrl({ list: value === 'templates' ? value : null, sort: null })}
          data={[
            { value: 'breaks', label: t('workingTime.breaks.title') },
            { value: 'templates', label: t('workingTime.templates.title') },
          ]}
        />
      }
    />
  )
}
