import { useQuery } from '@tanstack/react-query'
import { api } from '../../api/client'
import type { AddressAutocompleteConfigRead } from '../../api/types'
import { useAuth } from '../../auth/AuthContext'

/** The query key Firmendaten invalidates when the switch is saved. */
export const addressAutocompleteConfigKey = (dealershipId: string) => ['dealership', dealershipId, 'address-autocomplete'] as const

/**
 * KAN-37 (ADR-101): whether the active Betrieb's address forms offer Google
 * Places Autocomplete, and the browser key when they do. Off until the
 * answer arrives and off on any failure (no key is a silent off, as ADR-101
 * asks) — a form never waits for it, the
 * search field simply appears once the read lands. One cache entry per
 * Betrieb, shared by every address form on screen. A Verwaltung screen names
 * the Betrieb it administers (KAN-910 criterion 18, KAN-914); every other form
 * asks for the active one.
 */
export function useAddressAutocompleteConfig(ofDealershipId?: string): { enabled: boolean; browserKey: string | null; loaded: boolean } {
  const { activeDealership } = useAuth()
  const dealershipId = ofDealershipId ?? activeDealership?.id ?? ''
  const query = useQuery({
    queryKey: addressAutocompleteConfigKey(dealershipId),
    queryFn: () => api.get<AddressAutocompleteConfigRead>(`/dealerships/${dealershipId}/address-autocomplete`),
    enabled: dealershipId !== '',
    staleTime: 5 * 60 * 1000,
    retry: false,
  })
  const data = query.data
  // `loaded`: the server answered — what it said is then a fact, not a
  // default (Firmendaten's "no key" note reads it; a failed read
  // says nothing).
  if (data?.enabled && data.browserKey) return { enabled: true, browserKey: data.browserKey, loaded: true }
  return { enabled: false, browserKey: null, loaded: query.isSuccess }
}
