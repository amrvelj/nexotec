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
 * leave one after the other, so an answer never puts back a point ticked meanwhile. Mounted per
 * contract (`key`): what is remembered here is this contract's.
 */
export function useContractRegistration(contractId: string) {
  const queryClient = useQueryClient()
  const queryKey = ['sales-contract-registration', contractId]
  const path = `/sales/contracts/${contractId}/registration`
  const query = useQuery({ queryKey, queryFn: () => api.get<SalesContractRegistrationRead>(path) })
  const last = useRef<Promise<unknown>>(Promise.resolve())
  // Which version our own save made of which: a control pressed while another's save was on its way
  // still names the one before it. Our own answers only, never the cache, which a refusal refills:
  // a save by somebody else is refused as ever.
  const savedAs = useRef(new Map<number, number>())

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

  const edit = (version: number, change: SalesContractRegistrationUpdate) =>
    send(async () => {
      let current = version
      while (savedAs.current.has(current)) current = savedAs.current.get(current)!
      const updated = await api.patch<SalesContractRegistrationRead>(path, change, { 'If-Match': String(current) })
      const now = updated.version ?? 0
      if (now > current) savedAs.current.set(current, now)
      return updated
    })

  return {
    query,
    edit,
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
