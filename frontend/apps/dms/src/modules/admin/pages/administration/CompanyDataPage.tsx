import type { ReactNode } from 'react'
import { Alert, Skeleton, Stack } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { OnThisPage } from '../../components/administration/OnThisPage'
import { AddressAutocompleteSection } from '../../components/business/AddressAutocompleteSection'
import { BankingSection } from '../../components/business/BankingSection'
import { CopyConfigurationSection } from '../../components/business/CopyConfigurationSection'
import { FiscalDefaultsSection } from '../../components/business/FiscalDefaultsSection'
import { LegalIdentitySection } from '../../components/business/LegalIdentitySection'
import { LicencesSection } from '../../components/business/LicencesSection'
import {
  useBankAccounts,
  useConfigurationCopySources,
  useDealershipRecord,
  useDealershipSettings,
} from '../../components/business/useBusinessRecords'
import { useAdministeredDealership } from '../../../../shared/useAdministeredDealership'

/**
 * Verwaltung › Erweitert › Firmendaten (KAN-203; split off by KAN-910 criterion 25): the legal
 * and commercial data of the Betrieb (PRD "Dealership master data"; A-RULE-0) — legal identity,
 * banking, commercial and fiscal defaults, licences and memberships, address entry (KAN-37) and
 * «Konfiguration übernehmen von …» (KAN-220, the manager's only) — each section saving on its
 * own, with «Auf dieser Seite» beside them. A section that is not there for this session
 * (banking, ADR-100: 404 outside manager, finance and the auditor; the takeover without a
 * sister Betrieb) is not in the list either.
 *
 * Any role reads at the API; the writes are the manager's (a 403 is said beneath the section,
 * A-RULE-7). The screen is in Verwaltung, the Betriebs-Admin's and platform staff's (D-A-45).
 */
export function CompanyDataPage() {
  const { t } = useTranslation()
  const { dealershipId } = useAdministeredDealership()
  const dealership = useDealershipRecord(dealershipId)
  const settings = useDealershipSettings(dealershipId)
  const banking = useBankAccounts(dealershipId)
  const copySources = useConfigurationCopySources(dealershipId)

  const sections: { id: string; label: string; content: ReactNode }[] = []
  if (dealership.data) {
    sections.push({ id: 'legal-identity', label: t('business.legal.title'), content: <LegalIdentitySection dealership={dealership.data} /> })
    if (banking.shown) sections.push({ id: 'banking', label: t('business.banking.title'), content: <BankingSection dealershipId={dealershipId} /> })
    if (settings.data) {
      sections.push({
        id: 'fiscal-defaults',
        label: t('business.fiscal.title'),
        content: <FiscalDefaultsSection dealership={dealership.data} settings={settings.data} />,
      })
    }
    sections.push({ id: 'licences', label: t('business.licences.title'), content: <LicencesSection dealership={dealership.data} /> })
    if (settings.data) {
      sections.push({ id: 'address-entry', label: t('business.addressEntry.title'), content: <AddressAutocompleteSection settings={settings.data} /> })
    }
    if (copySources) {
      sections.push({
        id: 'copy-configuration',
        label: t('business.copyConfiguration.title'),
        content: <CopyConfigurationSection dealershipId={dealershipId} />,
      })
    }
  }

  return (
    <Stack gap="md">
      {(dealership.isError || settings.isError) && (
        <Alert color="red" role="alert">
          {t('business.loadError')}
        </Alert>
      )}
      {dealership.isLoading && <Skeleton height={240} radius="md" />}
      {sections.length > 0 && (
        // The list stands beside the sections while there is room, else under them.
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 24, alignItems: 'flex-start' }}>
          <Stack gap="lg" style={{ flex: '999 1 520px', minWidth: 0 }}>
            {sections.map((section) => (
              <div key={section.id} id={section.id}>
                {section.content}
              </div>
            ))}
          </Stack>
          <div style={{ flex: '1 1 200px', maxWidth: 240 }}>
            <OnThisPage sections={sections} />
          </div>
        </div>
      )}
    </Stack>
  )
}
