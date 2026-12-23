import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { HistoryList, HistoryRow, OverviewCard } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type { StockItemHistoryEntryRead, StockItemHistoryRead } from '../../../../api/types'
import { formatCurrencyChf, formatDate, formatDateOnly } from '../../../../utils/format'
import { translatedStockConditionLabel } from '../../stockOptions'

type Translate = (key: string, options?: Record<string, unknown>) => string

const K = 'stockDetail.history'
// The channel a publish cleared «Nicht inserieren» on: AutoScout24 is a name; the website is ours.
const MARKETPLACE_NAMES: Record<string, string> = { autoscout24: 'AutoScout24' }

const carHistoryKey = (stockItemId: string) => ['stock-item', stockItemId, 'history'] as const

function who(t: Translate, entry: StockItemHistoryEntryRead): string {
  if (entry.actorId == null) return t(`${K}.system`)
  return entry.actorLabel ?? t(`${K}.unknownUser`)
}

/** «head: detail, detail (who)» — a clause the entry has no fact for is left out. */
function sentence(t: Translate, entry: StockItemHistoryEntryRead, head: string, details: (string | null)[] = []): string {
  const shown = details.filter((d): d is string => d !== null && d !== '')
  const text = shown.length > 0 ? t(`${K}.withDetails`, { head, details: shown.join(', ') }) : head
  return t(`${K}.who`, { text, name: who(t, entry) })
}

/** KAN-1265 PR 7: an entry in the user's language. The server sends what happened and its facts. */
function historyText(t: Translate, entry: StockItemHistoryEntryRead, locale: string): string {
  const p = entry.params
  switch (entry.kind) {
    case 'intake':
      // A trade-in a contract's confirmation took in has no user: the board's nameless line.
      if (p.intakeKind === 'trade_in') return t(`${K}.intake.tradeIn`)
      if (entry.actorId == null) return t(`${K}.intake.plain`)
      if (entry.actorLabel == null) return t(`${K}.who`, { text: t(`${K}.intake.plain`), name: t(`${K}.unknownUser`) })
      return t(`${K}.intake.byUser`, { name: entry.actorLabel })
    case 'purchase_booked':
      return sentence(
        t,
        entry,
        p.purchaseDate ? t(`${K}.purchaseBooked.onDate`, { date: formatDateOnly(p.purchaseDate, locale) }) : t(`${K}.purchaseBooked.head`),
        [
          p.supplierLabel ? t(`${K}.purchaseBooked.supplier`, { supplier: p.supplierLabel }) : null,
          // Withheld «ohne Preise» (null): the clause goes, the entry stays.
          p.costBasis != null ? t(`${K}.purchaseBooked.costBasis`, { amount: formatCurrencyChf(p.costBasis) }) : null,
        ],
      )
    case 'purchase_storno':
      return sentence(t, entry, t(`${K}.purchaseStorno`), [p.reason ?? null])
    case 'condition_changed':
      return sentence(
        t,
        entry,
        t(`${K}.conditionChanged`, {
          from: p.fromCondition ? translatedStockConditionLabel(t, p.fromCondition) : '—',
          to: p.toCondition ? translatedStockConditionLabel(t, p.toCondition) : '—',
        }),
        [p.reason ?? null],
      )
    case 'not_for_listing_marked':
      return sentence(t, entry, t(`${K}.notForListing.marked`))
    case 'not_for_listing_undone':
      return sentence(t, entry, t(`${K}.notForListing.undone`))
    case 'not_for_listing_cleared': {
      const channel = p.channel === 'website' ? t('apiRefusal.channel.website') : p.channel ? (MARKETPLACE_NAMES[p.channel] ?? p.channel) : null
      return sentence(t, entry, t(`${K}.notForListing.cleared`), [channel ? t(`${K}.notForListing.clearedOn`, { channel }) : null])
    }
  }
}

export interface CarHistoryProps {
  stockItemId: string
  locale: string
}

/**
 * KAN-1265 PR 7: the car page's «Verlauf» — every entry Stock records of the car, oldest first, the
 * day (the Swiss calendar day of the instant) in a fixed column. The last block of the Details tab,
 * also for a car that left stock; never in present mode (the caller). Nothing while it loads or when
 * the read fails or is refused (no claim either way), and nothing for an empty list — every car
 * has its intake, so none is empty.
 */
export function CarHistory({ stockItemId, locale }: CarHistoryProps) {
  const { t } = useTranslation()
  const query = useQuery({
    queryKey: carHistoryKey(stockItemId),
    queryFn: () => api.get<StockItemHistoryRead>(`/inventory/stock-items/${stockItemId}/history`),
  })
  const entries = query.data?.items ?? []
  if (entries.length === 0) return null
  return (
    <section aria-label={t(`${K}.title`)} data-testid="car-history">
      <OverviewCard title={t(`${K}.title`)}>
        <HistoryList>
          {entries.map((entry) => (
            <HistoryRow key={entry.id} date={formatDate(entry.occurredAt, locale)}>
              {historyText(t, entry, locale)}
            </HistoryRow>
          ))}
        </HistoryList>
      </OverviewCard>
    </section>
  )
}
