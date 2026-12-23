import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api } from '../../../../api/client'
import { useIdempotencyKey } from '../../../../hooks/useIdempotencyKey'
import type { StockItemRead } from '../../../../api/types'

/**
 * KAN-1265 PR 6 (Anto, 22.12.2026): «Nicht inserieren» — one choice per car covering every
 * listing — and its «Rückgängig». Both send the stock item's If-Match (the mark is a fact on
 * the car); the mark's POST carries an Idempotency-Key, renewed after each success. The answer
 * is the car, put in its cache. A refusal stays until the next press (`refusal`).
 */
export function useNotForListing(item: StockItemRead) {
  const queryClient = useQueryClient()
  const key = useIdempotencyKey()
  const [pending, setPending] = useState(false)
  const [refusal, setRefusal] = useState<unknown>(null)
  const path = `/inventory/stock-items/${item.id}/not-for-listing`

  const send = async (write: () => Promise<StockItemRead>) => {
    if (pending) return
    setRefusal(null)
    setPending(true)
    try {
      queryClient.setQueryData(['stock-item', item.id], await write())
    } catch (err) {
      setRefusal(err)
    } finally {
      setPending(false)
    }
  }

  const mark = () =>
    send(async () => {
      const ifMatch = { 'If-Match': String(item.version) }
      const updated = await api.post<StockItemRead>(path, undefined, { ...ifMatch, ...key.headers([path, ifMatch]) })
      key.renew()
      return updated
    })
  const undo = () => send(() => api.delete<StockItemRead>(path, { 'If-Match': String(item.version) }))

  return { mark, undo, pending, refusal, clearRefusal: () => setRefusal(null) }
}
