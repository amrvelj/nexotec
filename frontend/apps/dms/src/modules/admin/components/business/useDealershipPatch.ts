import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api } from '../../../../api/client'
import type { DealershipRead, DealershipUpdate } from '../../../../api/types'
import { businessRefusalText } from '../../businessOptions'
import { dealershipKey } from '../../../../shared/dealershipQueryKeys'

/**
 * One PATCH of the dealership for one section of the Betrieb's screens: the
 * section's changes only, If-Match from the record the form was loaded
 * from (the caller's `loaded.version`), the refusal in the UI language. A success refreshes the record for
 * every section (the version moved).
 */
export function useDealershipPatch(dealershipId: string) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [error, setError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)
  const mutation = useMutation({
    mutationFn: ({ changes, version }: { changes: DealershipUpdate; version: number }) =>
      api.patch<DealershipRead>(`/dealerships/${dealershipId}`, changes, { 'If-Match': String(version) }),
    onSuccess: (updated) => {
      setError(null)
      setSaved(true)
      queryClient.setQueryData(dealershipKey(dealershipId), updated)
    },
    onError: (err) => {
      setSaved(false)
      setError(businessRefusalText(t, err))
    },
  })
  return { save: mutation.mutate, saving: mutation.isPending, error, clearError: () => setError(null), saved, resetSaved: () => setSaved(false) }
}
