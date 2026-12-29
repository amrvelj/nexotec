import { Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { useCanWrite } from '../../../auth/useCanWrite'
import { useAdministeredDealership } from '../../../shared/useAdministeredDealership'
import { DeductionPresetsSection } from '../components/valuationSettings/DeductionPresetsSection'

/**
 * Verwaltung › Verkauf › Bewertungen (KAN-1435; FR-A-67): what the Betrieb sets for its valuations; today
 * its list «Abzüge». Every role that reads valuations reads the list at the API, the Betriebs-Admin and
 * staff write it (`valuation_deduction_presets`); the screen opens for those two, as all of Verwaltung.
 */
export function ValuationSettingsPage() {
  const { t } = useTranslation()
  const { dealershipId } = useAdministeredDealership()
  const canWrite = useCanWrite('valuation_deduction_presets')
  return (
    <Stack gap="md">
      {!canWrite && (
        <Text c="dimmed" fz="sm">
          {t('valuationSettings.readOnly')}
        </Text>
      )}
      <DeductionPresetsSection dealershipId={dealershipId} canWrite={canWrite} />
    </Stack>
  )
}
