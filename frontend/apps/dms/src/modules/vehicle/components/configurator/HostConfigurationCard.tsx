import { Alert, Group, Loader, Stack } from '@mantine/core'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api } from '../../../../api/client'
import { CatalogueDetailsReload } from './CatalogueDetailsReload'
import { EnergyLabelFetch } from './EnergyLabelFetch'
import { ConfigurationSummaryCard } from './ConfigurationSummaryCard'
import type { ConfigurationRead } from '../../../../api/types'

export interface HostConfigurationCardProps {
  configurationId: string
  /** Offered only where the host lets the advisor edit (the offer workspace,
   * and the stock detail since KAN-510). */
  onOpenConfigurator?: (configuration: ConfigurationRead) => void
  /** KAN-510 — the stock detail names it «Konfiguration bearbeiten». */
  openConfiguratorLabel?: string
  /** KAN-459 — every host shows the stored configuration's technical data
   * (PRD-Stock FR-I-07 block 2); a full-width host widens the grid to four. */
  technicalDataColumns?: 2 | 3 | 4
  /** KAN-211 (ADR-123) — «Neu laden» under the card, on a catalogue-matched
   * configuration: the stock detail passes it for dealer managers and
   * platform staff; every other host leaves it out (the ticket's ruling:
   * the refresh lives on the stock car's technical data only). */
  canReloadCatalogueDetails?: boolean
  /** KAN-949 — the host's own facts say the first registration and the mileage; the card
   * leaves them out (`ConfigurationSummaryCard.hostShowsRegistrationAndMileage`). */
  hostShowsRegistrationAndMileage?: boolean
}

/**
 * C-F (KAN-10) — how a host that stores a `configurationId` shows it: it
 * loads the configuration and renders **the** `ConfigurationSummaryCard`.
 * Four hosts, one card; this wrapper only fetches.
 * `configurationHosts.test.ts` asserts no host renders a configuration any
 * other way.
 */
export function HostConfigurationCard({
  configurationId,
  onOpenConfigurator,
  openConfiguratorLabel,
  technicalDataColumns = 2,
  canReloadCatalogueDetails = false,
  hostShowsRegistrationAndMileage = false,
}: HostConfigurationCardProps) {
  const { t } = useTranslation()
  const query = useQuery({
    queryKey: ['configuration', configurationId],
    queryFn: () => api.get<ConfigurationRead>(`/configurations/${configurationId}`),
  })
  if (query.isLoading) return <Loader size="sm" />
  if (query.isError || !query.data) return <Alert color="red">{t('vehicleDetail.specification.loadError')}</Alert>
  const configuration = query.data
  return (
    <Stack gap="sm">
      <ConfigurationSummaryCard
        configuration={configuration}
        onOpenConfigurator={onOpenConfigurator ? () => onOpenConfigurator(configuration) : undefined}
        openConfiguratorLabel={openConfiguratorLabel}
        technicalDataColumns={technicalDataColumns}
        hostShowsRegistrationAndMileage={hostShowsRegistrationAndMileage}
      />
      {canReloadCatalogueDetails && configuration.catalogueVariantId && (
        <Group align="flex-start" gap="lg">
          <CatalogueDetailsReload catalogueVariantId={configuration.catalogueVariantId} configurationId={configurationId} />
          {/* KAN-927 (FR-I-18, D4 = A): the Energieetikette alone, again. */}
          <EnergyLabelFetch catalogueVariantId={configuration.catalogueVariantId} configurationId={configurationId} />
        </Group>
      )}
    </Stack>
  )
}
