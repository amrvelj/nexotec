// KAN-1265 (ADR-380 (6); Anto's ruling of 21.12.2026): the car page's badges,
// in the detail header's badge row under the car's name (the kit's one
// identity header, ADR-061) — the board's three in its order, then today's.
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Badge, StockConditionBadge, StockLifecycleBadge, StockReservationBadge } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import { LIVE_QUERY } from '../../../../api/queryClient'
import { formatDate } from '../../../../shared/format'
import { translatedStockConditionLabel, translatedStockLifecycleLabel, translatedStockReservationLabel } from '../../stockOptions'
import { purchaseBooked } from '../stockRowMenu'
import { isTradeInStockItem } from './tradeIn'
import type { PublishingRead, StockItemRead } from '../../../../api/types'

/**
 * Kind (Occasion / Neuwagen / Eintausch), purchase (Eingekauft / Nicht
 * eingekauft), «Auf AutoScout24 seit …» when published, «Wird nicht inseriert» when
 * chosen (KAN-1265 PR 6); then the plate, the
 * reservation or the day the car left stock, and «Storno ausstehend».
 * `display: contents`, so each badge is an item of the header's badge row.
 */
export function CarBadges({ item, locale }: { item: StockItemRead; locale: string }) {
  const { t } = useTranslation()
  // The Publikation tab's own read (one cache). Refused or failed: no listing badge.
  const publishingQuery = useQuery({
    queryKey: ['stock-item', item.id, 'publishing', 'autoscout24'],
    queryFn: () => api.get<PublishingRead>(`/inventory/stock-items/${item.id}/publishing/autoscout24`),
    ...LIVE_QUERY,
  })
  const publishing = publishingQuery.data
  // «Seit» is the last publish: a re-publish moves it (the read keeps no first one).
  const listedSince = publishing?.state === 'published' && publishing.lastPublishedAt ? formatDate(publishing.lastPublishedAt, locale) : null
  const leftStockDate = item.leftStockAt ? formatDate(item.leftStockAt, locale) : null
  const kind = isTradeInStockItem(item) ? 'tradeIn' : item.condition === 'new' ? 'new' : item.condition === 'used' ? 'used' : null

  return (
    <span data-testid="car-badges" style={{ display: 'contents' }}>
      {kind ? (
        <Badge tone="slate">{t(`stockDetail.hero.kind.${kind}`)}</Badge>
      ) : (
        // Demo and Tageszulassung have no kind on the board: today's condition badge says it.
        <StockConditionBadge condition={item.condition} label={translatedStockConditionLabel(t, item.condition)} />
      )}
      {purchaseBooked(item) ? (
        <Badge tone="success" dot>
          {t('stockDetail.hero.state.bought')}
        </Badge>
      ) : (
        // The board's violet; the kit's nearest tone is purple.
        <Badge tone="purple" dot>
          {t('stockDetail.hero.state.notBought')}
        </Badge>
      )}
      {listedSince && (
        <Badge tone="success" dot>
          {t('stockDetail.hero.listedSince', { date: listedSince })}
        </Badge>
      )}
      {/* KAN-1265 PR 6: «Nicht inserieren» chosen (the board's grey tag). */}
      {item.notForListingAt != null && <Badge tone="slate">{t('stockDetail.hero.notForListing')}</Badge>}
      {/* KAN-1129 (ADR-361): the car's current Kontrollschild in the group's register, shown where the car is. */}
      {item.plate && (
        <span
          data-testid="stock-header-plate"
          aria-label={`${t('stockDetail.header.currentPlate')} ${item.plate}`}
          title={t('stockDetail.header.currentPlate')}
        >
          <Badge tone="slate">{item.plate}</Badge>
        </span>
      )}
      {/* KAN-262: a car that left stock says when, in place of its reservation. */}
      {leftStockDate ? (
        <Badge tone="slate" dot>
          {t('stockDetail.leftStock.badge', { date: leftStockDate })}
        </Badge>
      ) : (
        <StockReservationBadge state={item.reservationState} label={translatedStockReservationLabel(t, item.reservationState)} />
      )}
      {item.lifecycleStatus === 'storno_pending' && (
        <StockLifecycleBadge status={item.lifecycleStatus} label={translatedStockLifecycleLabel(t, item.lifecycleStatus)} />
      )}
    </span>
  )
}
