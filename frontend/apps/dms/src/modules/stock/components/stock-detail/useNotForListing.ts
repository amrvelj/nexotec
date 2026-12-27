import { useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api } from '../../../../api/client'
import { useIdempotencyKey } from '../../../../shared/useIdempotencyKey'
import type { StockItemRead } from '../../../../api/types'
import { stockItemHistoryChanged } from './stockItemWritten'

/**
 * KAN-1265 PR 6 (Anto, 22.12.2026): «Nicht inserieren» — one choice per car covering every
 * listing — and its «Rückgängig». Both send the stock item's If-Match (the mark is a fact on
 * the car); the mark's POST carries an Idempotency-Key, renewed after each success. The answer
 * is the car, put in its cache. A refusal stays until the next press (`refusal`). A press while
 * one is on its way is ignored, by a ref: state alone lets a second press through before the
 * render (it would go out with the same, by then stale, version).
 */
export function useNotForListing(item: StockItemRead) {
  const queryClient = useQueryClient()
  const key = useIdempotencyKey()
  const [pending, setPending] = useState(false)
  const inFlight = useRef(false)
  const [refusal, setRefusal] = useState<unknown>(null)
  const path = `/inventory/stock-items/${item.id}/not-for-listing`

  const send = async (write: () => Promise<StockItemRead>) => {
    if (inFlight.current) return
    inFlight.current = true
    setRefusal(null)
    setPending(true)
    try {
      queryClient.setQueryData(['stock-item', item.id], await write())
      // KAN-1265 PR 7: the choice and its «Rückgängig» are entries of the car's «Verlauf».
      stockItemHistoryChanged(queryClient, item.id)
    } catch (err) {
      setRefusal(err)
    } finally {
      inFlight.current = false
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
