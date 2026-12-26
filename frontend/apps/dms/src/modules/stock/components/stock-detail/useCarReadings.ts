import { useQuery } from '@tanstack/react-query'
import { api } from '../../../../api/client'
import { useReadsScreen } from '../../../../auth/useReadsScreen'
import type { ConfigurationRead, StockItemRead, ValuationRead } from '../../../../api/types'
import { isTradeInStockItem } from './tradeIn'

export interface CarReadings {
  /** The car's configuration (its technical record), once read; null without one. */
  configuration: ConfigurationRead | null
  /** Whether the configuration's read is over (or there is none to read): only then may a
   * missing configuration, or a configuration without catalogue pictures, be said. */
  configurationSettled: boolean
  firstRegistrationDate: string | null
  odometerKm: number | null
}

/**
 * KAN-1065 — a pipeline item has no first registration or km of its own
 * before its purchase (ADR-045): its configuration is the car's technical
 * record. A trade-in confirmed without a configuration brings its car in its
 * valuation (the item's `valuationRef`, ADR-074): that is where its first
 * registration and km stand. The item's own values win once set. A user who
 * does not read Bewertungen (KAN-872) is told neither.
 *
 * KAN-1265: one reading for the car page's key facts and the Details tab, so
 * the two never say different things. The configuration query shares
 * `HostConfigurationCard`'s cache key.
 */
export function useCarReadings(item: StockItemRead): CarReadings {
  const readsValuations = useReadsScreen('/valuations')
  const configurationQuery = useQuery({
    queryKey: ['configuration', item.configurationId],
    queryFn: () => api.get<ConfigurationRead>(`/configurations/${item.configurationId}`),
    enabled: item.configurationId != null,
  })
  const fromConfiguration = {
    firstRegistrationDate: configurationQuery.data?.firstRegistrationDate ?? null,
    mileageKm: configurationQuery.data?.mileageKm ?? null,
  }
  const valuationQuery = useQuery({
    queryKey: ['valuation', item.valuationRefId],
    queryFn: () => api.get<ValuationRead>(`/valuations/${item.valuationRefId}`),
    enabled:
      readsValuations &&
      isTradeInStockItem(item) &&
      item.valuationRefId != null &&
      (item.configurationId == null || configurationQuery.isFetched) &&
      ((item.firstRegistrationDate ?? fromConfiguration.firstRegistrationDate) == null ||
        (item.odometerKm ?? fromConfiguration.mileageKm) == null),
    retry: false,
  })
  return {
    configuration: configurationQuery.data ?? null,
    configurationSettled: item.configurationId == null || configurationQuery.isFetched,
    firstRegistrationDate:
      item.firstRegistrationDate ?? fromConfiguration.firstRegistrationDate ?? valuationQuery.data?.vehicleFirstRegistration ?? null,
    odometerKm: item.odometerKm ?? fromConfiguration.mileageKm ?? valuationQuery.data?.mileage ?? null,
  }
}
