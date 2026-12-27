import { useQueryClient } from '@tanstack/react-query'
import { api } from '../../../../api/client'
import { useIdempotencyKey } from '../../../../shared/useIdempotencyKey'
import type { MarketplaceChannel } from '../../../../api/types'
import { stockItemHistoryChanged } from './stockItemWritten'

/**
 * A marketplace listing's publish and unpublish — the Publikation tab's and
 * the car page's open point «Nicht publiziert» (KAN-1265) send the same
 * request. KAN-266: one Idempotency-Key per submission — a retry after a
 * failed send reuses it; every successful write renews it, so a key left by
 * a write whose response was lost never replays that first answer for a
 * later, different request (an unpublish after a publish would leave the
 * listing live). Each answer has the channel's listing read again.
 */
export function useChannelPublishing(stockItemId: string) {
  const queryClient = useQueryClient()
  const channelKey = useIdempotencyKey()
  const invalidate = (channel: MarketplaceChannel) =>
    queryClient.invalidateQueries({ queryKey: ['stock-item', stockItemId, 'publishing', channel] })

  const publish = async (channel: MarketplaceChannel) => {
    const path = `/inventory/stock-items/${stockItemId}/publishing/${channel}/publish`
    await api.post(path, undefined, channelKey.headers([path]))
    channelKey.renew()
    void invalidate(channel)
    // KAN-1265 PR 6: publishing withdraws «Nicht inserieren» on the server: read the car again.
    void queryClient.invalidateQueries({ queryKey: ['stock-item', stockItemId], exact: true })
    // KAN-1265 PR 7–8: the publish (and a clearing) are entries of the car's «Verlauf».
    stockItemHistoryChanged(queryClient, stockItemId)
  }

  const unpublish = async (channel: MarketplaceChannel) => {
    const path = `/inventory/stock-items/${stockItemId}/publishing/${channel}/unpublish`
    const body = { confirm: true }
    await api.post(path, body, channelKey.headers([path, body]))
    channelKey.renew()
    void invalidate(channel)
    // KAN-926: a listed car cannot be deleted; the car says so (`deleteBlockedBy`): read it again.
    void queryClient.invalidateQueries({ queryKey: ['stock-item', stockItemId], exact: true })
    stockItemHistoryChanged(queryClient, stockItemId) // KAN-1265 PR 8b: the withdrawal is an entry
  }

  return { publish, unpublish }
}
