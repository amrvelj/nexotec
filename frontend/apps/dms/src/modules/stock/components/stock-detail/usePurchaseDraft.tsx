import { useState, type ReactNode } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { DiscardQuestion } from '@nexotec/ui-kit'
import { api, ApiError } from '../../../../api/client'
import type { PurchaseDraftRead, PurchaseDraftWrite } from '../../../../api/types'
import { stockItemHistoryChanged } from './stockItemWritten'

/** The car's purchase draft (`GET …/purchase-draft`): null when the car holds none (404). */
export const purchaseDraftKey = (stockItemId: string) => ['stock-item', stockItemId, 'purchase-draft'] as const

/**
 * KAN-1265 PR 13b (ADR-456; Anto, 26.12.2026, rulings oo, pp, ss, uu): the draft the purchase resumes. Read
 * only while the purchase opens on a car whose read names one (`purchaseDraft`), afresh each time — a
 * colleague may have saved it since (oo: the draft is the car's, not the user's).
 */
export function usePurchaseDraftRead(stockItemId: string, enabled: boolean) {
  return useQuery({
    queryKey: purchaseDraftKey(stockItemId),
    queryFn: async (): Promise<PurchaseDraftRead | null> => {
      try {
        return await api.get<PurchaseDraftRead>(`/inventory/stock-items/${stockItemId}/purchase-draft`)
      } catch (err) {
        // Discarded or booked since the car was read: the purchase opens empty.
        if (err instanceof ApiError && err.status === 404) return null
        throw err
      }
    },
    enabled,
    staleTime: 0,
    // Read once as the purchase opens; the form keeps what it started with.
    refetchOnWindowFocus: false,
  })
}

/**
 * «Später weitermachen» (ruling uu: only on that press, never automatically): the whole form as it stands,
 * `PUT …/purchase-draft` with the draft's version (0 while the car holds none). The car is read again, so
 * its open point says «Einkauf weiter erfassen». A stale version (a colleague saved it meanwhile) is
 * thrown as the server's 409, whose `currentVersion` the next press sends: it then keeps this form.
 */
export function usePurchaseDraftSave(stockItemId: string, knownVersion: number) {
  const queryClient = useQueryClient()
  // The version a stale press was answered with: the next press sends it (and so keeps this form).
  const [answered, setAnswered] = useState<number | null>(null)
  const save = async (draft: PurchaseDraftWrite): Promise<void> => {
    try {
      const saved = await api.put<PurchaseDraftRead>(`/inventory/stock-items/${stockItemId}/purchase-draft`, draft, {
        'If-Match': String(answered ?? knownVersion),
      })
      setAnswered(null)
      queryClient.setQueryData(purchaseDraftKey(stockItemId), saved)
      void queryClient.invalidateQueries({ queryKey: ['stock-item', stockItemId], exact: true })
    } catch (err) {
      const current = err instanceof ApiError && err.status === 409 ? err.details?.currentVersion : undefined
      if (typeof current === 'number') setAnswered(current)
      throw err
    }
  }
  // Each opening starts from the draft it read: a version answered to an earlier opening is dropped.
  return { save, reset: () => setAnswered(null) }
}

/**
 * «Entwurf verwerfen» (rulings pp, tt): asked first — «Einkaufsentwurf verwerfen?» — then `DELETE
 * …/purchase-draft` with the draft's version; the Verlauf then says «Einkaufsentwurf verworfen (Name)» (qq).
 * The open point and the resumed purchase both ask through it. A refusal (a colleague saved or discarded
 * it meanwhile, the car was bought) is kept for the page to say.
 */
export function usePurchaseDraftDiscard(stockItemId: string): {
  ask: (version: number, after?: () => void) => void
  question: ReactNode
  refusal: unknown
  clearRefusal: () => void
} {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [pending, setPending] = useState<{ version: number; after?: () => void } | null>(null)
  const [refusal, setRefusal] = useState<unknown>(null)

  const discard = async (version: number, after?: () => void) => {
    setRefusal(null)
    try {
      await api.delete(`/inventory/stock-items/${stockItemId}/purchase-draft`, { 'If-Match': String(version) })
      queryClient.setQueryData(purchaseDraftKey(stockItemId), null)
      after?.()
    } catch (err) {
      setRefusal(err)
    } finally {
      // Discarded, or refused because it changed or went: the car and its Verlauf are read again either way.
      void queryClient.invalidateQueries({ queryKey: ['stock-item', stockItemId], exact: true })
      stockItemHistoryChanged(queryClient, stockItemId)
    }
  }

  const question = (
    <DiscardQuestion
      opened={pending != null}
      title={t('stockDetail.purchase.draft.discardQuestion')}
      discardLabel={t('stockDetail.purchase.draft.discard')}
      keepLabel={t('stockDetail.purchase.draft.keep')}
      onDiscard={() => {
        const asked = pending
        setPending(null)
        if (asked) void discard(asked.version, asked.after)
      }}
      onKeep={() => setPending(null)}
    />
  )
  return {
    ask: (version, after) => setPending({ version, after }),
    question,
    refusal,
    clearRefusal: () => setRefusal(null),
  }
}
