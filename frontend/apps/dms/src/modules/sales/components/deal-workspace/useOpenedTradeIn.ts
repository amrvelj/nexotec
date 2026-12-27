import { useRef } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api } from '../../../../api/client'
import type { SalesDealOwnerType, SalesPricedDealRead } from '../../../../api/types'
import type { DealSaveQueue } from '../../../../shared/useSaveQueue'
import { isStaleVersion } from '../../../../shared/apiRefusal'

/** The trade-in is not the one the seller was looking at any more; `deal` is the deal as it now is. */
export class TradeInChangedError<D> extends Error {
  readonly deal: D

  constructor(deal: D) {
    super('the trade-in changed since the form or the question was opened')
    this.deal = deal
  }
}

/** What the trade-in card shows. Compared instead of the version, which the seller's own price
 * edits raise too: those must refuse nothing. */
const shown = (deal: SalesPricedDealRead): string =>
  JSON.stringify([
    deal.tradeInVin ?? null,
    deal.tradeInLabel ?? null,
    deal.tradeInValue != null ? Number(deal.tradeInValue) : null,
    deal.tradeInValuationId ?? null,
    deal.tradeInConfigurationId ?? null,
  ])

/**
 * KAN-1331 — the trade-in form and its removal question show the deal as it was when they opened,
 * while the save queue sends the version the deal has when they are sent: a refetch in between let
 * them overwrite a colleague's change under a current If-Match (KAN-442's hazard). `open` keeps
 * the trade-in shown; `save` sends only while it is still the deal's, else it throws
 * `TradeInChangedError` with the deal as it now is. When the server refuses the version the deal is
 * read again: with the same trade-in the save is sent once more, since it overwrites nothing. A
 * second refusal, or a deal that cannot be read again, leaves the server's own, and the form keeps
 * what was typed.
 */
export function useOpenedTradeIn<D extends SalesPricedDealRead>(
  ownerType: SalesDealOwnerType,
  dealId: string,
  save: DealSaveQueue<D>['save'],
) {
  const queryClient = useQueryClient()
  const opened = useRef('')
  return {
    open: (deal: D) => {
      opened.current = shown(deal)
    },
    save: async (send: (current: D) => Promise<D>): Promise<D | undefined> => {
      const attempt = () =>
        save((current) => {
          if (shown(current) !== opened.current) throw new TradeInChangedError(current)
          return send(current)
        })
      try {
        return await attempt()
      } catch (err) {
        if (!isStaleVersion(err)) throw err
        const offer = ownerType === 'offer'
        // Read here, not by the page's own query: a page whose query failed shows no form at all.
        const read = await api.get<D>(`/sales/${offer ? 'offers' : 'contracts'}/${dealId}`).catch(() => null)
        if (!read) throw err
        // Never over a newer copy: another save of the page may have landed meanwhile.
        const now = queryClient.setQueryData<D>([offer ? 'sales-offer' : 'sales-contract', dealId], (cached) =>
          cached && cached.version > read.version ? cached : read,
        )
        if (shown(now ?? read) === opened.current) return attempt()
        throw new TradeInChangedError(now ?? read)
      }
    },
  }
}
