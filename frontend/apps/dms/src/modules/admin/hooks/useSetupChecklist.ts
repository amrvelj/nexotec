import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api } from '../../../api/client'
import type { SetupChecklistRead } from '../../../api/types'

export const setupChecklistKey = (dealershipId: string) => ['setup-checklist', dealershipId]

/** A Betrieb's setup checklist (KAN-214; D-A-21), derived on read. The checklist's own page and
 * the overview «Erweitert» (KAN-910 criterion 22) share one query. In the UI language: it names
 * the legal documents still to accept. */
export function useSetupChecklist(dealershipId: string) {
  const { i18n } = useTranslation()
  return useQuery({
    queryKey: [...setupChecklistKey(dealershipId), i18n.language],
    queryFn: () =>
      api.get<SetupChecklistRead>(`/dealerships/${dealershipId}/setup-checklist`, { 'Accept-Language': i18n.language }),
    enabled: dealershipId !== '',
  })
}
