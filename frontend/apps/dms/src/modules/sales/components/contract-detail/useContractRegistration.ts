import { useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api, ApiError } from '../../../../api/client'
import type {
  SalesContractRegistrationPointRead,
  SalesContractRegistrationPointUpdate,
  SalesContractRegistrationRead,
  SalesContractRegistrationUpdate,
} from '../../../../api/types'
import { apiRefusalText } from '../../../../utils/apiRefusal'

/** Sends one change and puts the registration it answers with on the page. */
type Send = () => Promise<void>

/**
 * KAN-1378 (HO-04): a signed contract's registration («Einlösung») and its two writes, each under
 * the `If-Match` of what it changes: the registration's own version, or the one point's. Saves
 * leave one after the other, so an answer never puts back a point ticked meanwhile.
 */
export function useContractRegistration(contractId: string) {
  const queryClient = useQueryClient()
  const queryKey = ['sales-contract-registration', contractId]
  const path = `/sales/contracts/${contractId}/registration`
  const query = useQuery({ queryKey, queryFn: () => api.get<SalesContractRegistrationRead>(path) })
  const last = useRef<Promise<unknown>>(Promise.resolve())

  const send = (request: () => Promise<SalesContractRegistrationRead>): Promise<void> => {
    const sent = last.current.then(request).then(
      (updated) => {
        queryClient.setQueryData(queryKey, updated)
      },
      (err: unknown) => {
        // Changed or moved off the list by somebody else: the page shows what stands now.
        if (err instanceof ApiError && err.status === 409) void queryClient.invalidateQueries({ queryKey })
        throw err
      },
    )
    last.current = sent.catch(() => undefined)
    return sent
  }

  return {
    query,
    edit: (version: number, change: SalesContractRegistrationUpdate) =>
      send(() => api.patch<SalesContractRegistrationRead>(path, change, { 'If-Match': String(version) })),
    savePoint: (code: SalesContractRegistrationPointRead['code'], version: number, body: SalesContractRegistrationPointUpdate) =>
      send(() => api.put<SalesContractRegistrationRead>(`${path}/points/${code}`, body, { 'If-Match': String(version) })),
  }
}

/** One control's save: whether it is under way, and why it was refused. */
export function useRegistrationSave() {
  const { t } = useTranslation()
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const run = async (send: Send): Promise<boolean> => {
    setSaving(true)
    setError(null)
    try {
      await send()
      return true
    } catch (err) {
      setError(apiRefusalText(t, err, 'contractDetail.registration.saveFailed'))
      return false
    } finally {
      setSaving(false)
    }
  }
  return { saving, error, run, dismiss: () => setError(null) }
}
