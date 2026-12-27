import { Alert, Skeleton, Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { HintLine } from '@nexotec/ui-kit'
import { AddressesSection } from '../../components/business/AddressesSection'
import { CorrespondenceSection } from '../../components/business/CorrespondenceSection'
import { useDealershipRecord } from '../../components/business/useBusinessRecords'
import { advancedSectionPath } from '../../../../shared/administrationMenus'
import { useAdministeredDealership } from '../../../../shared/useAdministeredDealership'

/**
 * Verwaltung › Betrieb › Adresse und Kontakt (KAN-203; split off by KAN-910 criterion 25): where
 * the Betrieb is reached — its addresses, telephone, e-mail and website — and the language it
 * writes in, each section saving on its own. The legal and fiscal data are Erweitert ›
 * Firmendaten, which the last line leads to.
 *
 * Any role reads at the API; the writes are the manager's (A-RULE-7). The screen is in
 * Verwaltung, the Betriebs-Admin's and platform staff's (D-A-45).
 */
export function BusinessAddressPage() {
  const { t } = useTranslation()
  const { dealershipId } = useAdministeredDealership()
  const dealership = useDealershipRecord(dealershipId)

  return (
    <Stack gap="md">
      <Text c="dimmed" fz="sm">
        {t('business.addressAndContactSubtitle')}
      </Text>
      {dealership.isError && (
        <Alert color="red" role="alert">
          {t('business.loadError')}
        </Alert>
      )}
      {dealership.isLoading && <Skeleton height={240} radius="md" />}
      {dealership.data && (
        <>
          <AddressesSection dealership={dealership.data} />
          <CorrespondenceSection dealership={dealership.data} />
        </>
      )}
      <HintLine href={advancedSectionPath({ id: 'company-data' })} linkLabel={t('business.companyDataLink')} linkComponent={Link}>
        {t('business.companyDataElsewhere')}
      </HintLine>
    </Stack>
  )
}
