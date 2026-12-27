import { useMemo } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api } from '../../../api/client'
import type { ContactGroupList, ContactGroupRead } from '../../../api/types'
import { useAuth } from '../../../auth/AuthContext'
import { LABEL_FIELD, resolveLanguage } from '../../../shared/useReferenceValueOptions'

export const contactGroupsKey = (dealershipId: string) => ['contact-groups', dealershipId] as const

/**
 * KAN-466 — the platform's contact groups as the active Betrieb sees them
 * (`GET /v1/dealerships/{id}/contact-groups`): every group, its four labels,
 * whether Nexotec keeps it active and whether this Betrieb has it on.
 * `label(code)` names any code a contact carries — switched off, withdrawn
 * or a sister Betrieb's included; `offered` are the codes a picker offers.
 * A Verwaltung screen names the Betrieb it administers (KAN-910 criterion 18,
 * `useAdministeredDealership`); without one it is the active Betrieb.
 */
export function useContactGroups(administeredDealershipId?: string) {
  const { i18n, t } = useTranslation()
  const { activeDealership } = useAuth()
  const dealershipId = administeredDealershipId ?? activeDealership?.id ?? ''
  const query = useQuery({
    queryKey: contactGroupsKey(dealershipId),
    queryFn: () => api.get<ContactGroupList>(`/dealerships/${dealershipId}/contact-groups`),
    enabled: dealershipId !== '',
    staleTime: 60_000,
  })
  const field = LABEL_FIELD[resolveLanguage(i18n.language)]
  // KAN-1132 — keyed on the data, not on `query`: `useQuery` hands back a new
  // result object on every render, so keyed on it `label` and `items` were new
  // on every render too, and the contact list rebuilt its 48 columns on every
  // render of the page (each column toggle). The data keeps its identity until
  // it changes (TanStack Query's structural sharing).
  const data = query.data
  const groups = useMemo(() => {
    const items: ContactGroupRead[] = data?.items ?? []
    const byCode = new Map(items.map((item) => [item.valueCode, item]))
    const label = (code: string) => {
      const item = byCode.get(code)
      return item ? item[field] : t('contactGroups.field.unknown', { code })
    }
    const offered = new Set(items.filter((item) => item.enabled).map((item) => item.valueCode))
    return { items, label, offered }
  }, [data, field, t])
  return { dealershipId, query, ...groups }
}
