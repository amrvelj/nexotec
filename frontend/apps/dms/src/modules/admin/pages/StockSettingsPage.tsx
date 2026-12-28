import { Alert, Skeleton, Stack } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { AgeingAlertsSection } from '../components/stockSettings/AgeingAlertsSection'
import { useDealershipRecord } from '../components/business/useBusinessRecords'
import { useAdministeredDealership } from '../../../shared/useAdministeredDealership'

/**
 * Verwaltung › Verkauf › Bestand (KAN-1628; A-RULE-0): what the Betrieb sets for its stock. Today
 * one section, the ageing hints (PRD-Stock FR-I-14). Licensed with `sales`, like Stock itself.
 */
export function StockSettingsPage() {
  const { t } = useTranslation()
  const { dealershipId } = useAdministeredDealership()
  const dealership = useDealershipRecord(dealershipId)

  return (
    <Stack gap="md">
      {dealership.isError && (
        <Alert color="red" role="alert">
          {t('business.loadError')}
        </Alert>
      )}
      {dealership.isLoading && <Skeleton height={200} radius="md" />}
      {dealership.data && <AgeingAlertsSection dealership={dealership.data} />}
    </Stack>
  )
}
