import { useQuery } from '@tanstack/react-query'
import { ApiError, api } from '../../../../api/client'
import type { BankAccountList, ConfigurationCopySourceList, DealershipRead, DealershipSettingsRead } from '../../../../api/types'
import { useAuth } from '../../../../auth/AuthContext'
import { useAdministeredDealership } from '../../../../shared/useAdministeredDealership'
import { bankAccountsKey, dealershipKey, settingsKey } from '../../../../shared/dealershipQueryKeys'

// What the Betrieb's own screens read — «Adresse und Kontakt», «Firmendaten» — each record under
// one key, so a section saved on one screen is current on the other.

export function useDealershipRecord(dealershipId: string) {
  return useQuery({
    queryKey: dealershipKey(dealershipId),
    queryFn: () => api.get<DealershipRead>(`/dealerships/${dealershipId}`),
    enabled: dealershipId !== '',
  })
}

export function useDealershipSettings(dealershipId: string) {
  return useQuery({
    queryKey: settingsKey(dealershipId),
    queryFn: () => api.get<DealershipSettingsRead>(`/dealerships/${dealershipId}/settings`),
    enabled: dealershipId !== '',
  })
}

/** The bank accounts, and whether their section is there at all: ADR-100 answers 404 to a role
 * that may not see them — nothing to show, not an error. */
export function useBankAccounts(dealershipId: string) {
  const accounts = useQuery({
    queryKey: bankAccountsKey(dealershipId),
    queryFn: () => api.get<BankAccountList>(`/dealerships/${dealershipId}/bank-accounts`),
    retry: false,
    enabled: dealershipId !== '',
  })
  const refused = accounts.error instanceof ApiError && accounts.error.status === 404
  return { accounts, shown: !refused && !accounts.isPending }
}

/** The sister Betriebe whose configuration may be taken over: the Betriebs-Admin's only (the API
 * answers anyone else 404); none, and the section is not there. */
export function useConfigurationCopySources(dealershipId: string): ConfigurationCopySourceList | undefined {
  const { isActiveDealershipManager } = useAuth()
  const { byStaff } = useAdministeredDealership()
  const offered = isActiveDealershipManager && !byStaff
  const sources = useQuery({
    queryKey: ['dealership', dealershipId, 'copy-configuration-sources'],
    queryFn: () => api.get<ConfigurationCopySourceList>(`/dealerships/${dealershipId}/copy-configuration/sources`),
    enabled: dealershipId !== '' && offered,
  })
  return offered && sources.data && sources.data.items.length > 0 ? sources.data : undefined
}
