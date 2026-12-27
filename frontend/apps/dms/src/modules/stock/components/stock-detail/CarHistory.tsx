import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { HistoryList, HistoryRow, OverviewCard } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type { DeleteBlocker, StockItemHistoryEntryRead, StockItemHistoryRead, TakeOverTyres } from '../../../../api/types'
import { calendarWeek, formatCurrencyChf, formatDate, formatDateOnly } from '../../../../shared/format'
import { translatedStockConditionLabel } from '../../stockOptions'
import { stockItemHistoryKey } from './stockItemWritten'

type Translate = (key: string, options?: Record<string, unknown>) => string

const K = 'stockDetail.history'
// The channels a publish clears «Nicht inserieren» on, each worded as it reads mid-sentence
// («auf der eigenen Website publiziert»); another code keeps its name.
const CLEARED_ON = new Set(['autoscout24', 'website'])
// What keeps a car whose contract was cancelled, by «Löschen»'s own reasons — but «its contract runs», which cannot be one.
const KEPT_BECAUSE: Partial<Record<DeleteBlocker, string>> = {
  stock_item_delete_left_stock: 'leftStock',
  stock_item_delete_bought: 'bought',
  stock_item_delete_reserved: 'reserved',
  stock_item_delete_listed: 'listed',
  stock_item_delete_ledger: 'ledger',
  stock_item_delete_purchase_draft: 'purchaseDraft',
}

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

/**
 * KAN-1265 PR 9a (Anto, 24.12.2026): a change of one of the order's dates — `set` when it was empty
 * before, `removed` when it is empty after, else `changed`. (A date row always has a side: its writer
 * records only a change.)
 */
function orderChange(t: Translate, key: 'date' | 'delivery', from: string | null, to: string | null): string {
  if (to !== null) return t(from !== null ? `${K}.order.${key}.changed` : `${K}.order.${key}.set`, { from, to })
  return t(`${K}.order.${key}.removed`, { from: from ?? '—' })
}

/**
 * The supplier: removed only when the server says the order names none after it (`supplierRemoved`),
 * never because a name is missing — a contact Contact no longer has is named by nobody (Anto,
 * 23.12.2026: an erasure there removes it here). An old name not sent drops «statt …»; a removal
 * naming nobody reads «Lieferant entfernt»; a change to a contact named by nobody «Lieferant geändert».
 */
function orderSupplierChange(t: Translate, p: StockItemHistoryEntryRead['params']): string {
  const from = p.fromSupplierLabel ?? null
  const to = p.supplierLabel ?? null
  if (p.supplierRemoved) return from !== null ? t(`${K}.order.supplier.removed`, { from }) : t(`${K}.order.supplier.removedUnnamed`)
  if (to === null) return from !== null ? t(`${K}.order.supplier.changedUnnamedFrom`, { from }) : t(`${K}.order.supplier.changedUnnamed`)
  return t(from !== null ? `${K}.order.supplier.changed` : `${K}.order.supplier.set`, { from, to })
}

/** KAN-1265 PR 7: an entry in the user's language. The server sends what happened and its facts. */
function historyText(t: Translate, entry: StockItemHistoryEntryRead, locale: string): string {
  const p = entry.params
  switch (entry.kind) {
    case 'intake':
      // A car a contract's confirmation took in has no user (Stock's consumer made it), and its intake
      // names nobody — never «(System)», which is for the other kinds: the board's nameless
      // «Als Eintausch aufgenommen» for a trade-in, «Für einen Vertrag aufgenommen» for the car the
      // contract ordered. A car taken in at the Stock list (`manual`: the configurator, the hand-typed
      // form before KAN-463, a configuration attached later — the server cannot tell them apart) names
      // who took it in, «Aufgenommen von …»; without a user it reads a bare «Aufgenommen».
      if (p.intakeKind === 'trade_in') return t(`${K}.intake.tradeIn`)
      if (p.intakeKind === 'contract') return t(`${K}.intake.contract`)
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
      const on = p.channel
        ? CLEARED_ON.has(p.channel)
          ? t(`${K}.notForListing.clearedOn.${p.channel}`)
          : t(`${K}.notForListing.clearedOn.other`, { channel: p.channel })
        : null
      return sentence(t, entry, t(`${K}.notForListing.cleared`), [on])
    }
    // KAN-1265 PR 8a (Anto, 23.12.2026): the other changes Stock already audits.
    case 'vin_corrected':
      return sentence(t, entry, t(`${K}.vin.corrected`, { from: p.fromVin ?? '—', to: p.toVin ?? '—' }), [p.reason ?? null])
    case 'vin_corrected_at_purchase':
      return sentence(t, entry, t(`${K}.vin.atPurchase`, { from: p.fromVin ?? '—', to: p.toVin ?? '—' }))
    case 'configuration_attached':
      return sentence(t, entry, t(`${K}.configurationAttached`, { label: p.configurationLabel ?? '—' }))
    case 'supplier_vat_status_overridden':
      // The server sends this row only with a bool (a required field of the booking, recorded as sent).
      return sentence(t, entry, t(p.supplierIsVatRegistered === false ? `${K}.supplierVat.notRegistered` : `${K}.supplierVat.registered`))
    case 'notional_input_tax_override': {
      // Switched off (Anto, 23.12.2026): «… entfernt», no amount, so every reader reads the same. Otherwise
      // the amount is withheld «ohne Preise» (null): the clause goes, the reason stays.
      const head =
        p.notionalInputTaxApplicable === false
          ? t(`${K}.notionalInputTax.removed`)
          : p.notionalInputTaxAmount != null
            ? t(`${K}.notionalInputTax.withAmount`, { amount: formatCurrencyChf(p.notionalInputTaxAmount) })
            : t(`${K}.notionalInputTax.head`)
      return t(`${K}.who`, { text: p.reason ? t(`${K}.withReason`, { text: head, reason: p.reason }) : head, name: who(t, entry) })
    }
    case 'vehicle_merged':
      // The server sends a merge only with the VIN after it (a merged item always has one).
      return sentence(t, entry, t(`${K}.vehicleMerged.withVin`, { vin: p.toVin }))
    // KAN-1265 PR 8b: the board's own words for the price and AutoScout24, Anto's for the rest.
    case 'sale_price_changed': {
      const from = p.fromPrice != null ? formatCurrencyChf(p.fromPrice) : null
      const to = p.toPrice != null ? formatCurrencyChf(p.toPrice) : null
      // Anto, 23.12.2026: a cleared price reads «Verkaufspreis CHF {alt} entfernt», exactly.
      if (to == null) return sentence(t, entry, t(`${K}.salePrice.removed`, { from: from ?? '—' }))
      if (from == null) return sentence(t, entry, t(`${K}.salePrice.set`, { to }))
      const text = t(`${K}.salePrice.changed`, { from, to })
      // The board's «, Inserat aktualisiert» goes with «… geändert» only: the car was on AutoScout24 then,
      // and its listing was re-sent with the change.
      return sentence(t, entry, p.publishedOn?.includes('autoscout24') ? t(`${K}.salePrice.listingUpdated`, { text }) : text)
    }
    case 'listing_published':
    case 'listing_withdrawn': {
      const which = entry.kind === 'listing_published' ? 'published' : 'withdrawn'
      return sentence(
        t,
        entry,
        p.channel === 'autoscout24' || p.channel == null
          ? t(`${K}.listing.${which}.autoscout24`)
          : t(`${K}.listing.${which}.other`, { channel: p.channel }),
      )
    }
    case 'website_listed':
      return sentence(t, entry, t(`${K}.website.listed`))
    case 'website_unlisted':
      return sentence(t, entry, t(`${K}.website.unlisted`))
    // A day's photo writes of one user come folded, with their count (the server's fold).
    case 'photos_added':
      return sentence(t, entry, t(`${K}.photos.added`, { count: p.photoCount ?? 1 }))
    case 'photos_removed':
      return sentence(t, entry, t(`${K}.photos.removed`, { count: p.photoCount ?? 1 }))
    case 'photos_reordered':
      return sentence(t, entry, t(`${K}.photos.reordered`))
    // KAN-1265 PR 9a: «Bestellung erfassen». The delivery date reads as its calendar week only.
    case 'order_recorded': {
      const supplier = p.supplierLabel ?? null
      const date = p.orderDate ? formatDateOnly(p.orderDate, locale) : null
      const where =
        supplier !== null && date !== null
          ? t(`${K}.order.recorded.supplierOnDate`, { supplier, date })
          : supplier !== null
            ? t(`${K}.order.recorded.supplier`, { supplier })
            : date !== null
              ? t(`${K}.order.recorded.onDate`, { date })
              : null
      const delivery = p.expectedDelivery ? t(`${K}.order.recorded.delivery`, { week: calendarWeek(p.expectedDelivery) }) : null
      return sentence(t, entry, t(`${K}.order.recorded.head`), [where, delivery])
    }
    case 'order_supplier_changed':
      return sentence(t, entry, orderSupplierChange(t, p))
    case 'order_date_changed':
      return sentence(
        t,
        entry,
        orderChange(
          t,
          'date',
          p.fromOrderDate ? formatDateOnly(p.fromOrderDate, locale) : null,
          p.orderDate ? formatDateOnly(p.orderDate, locale) : null,
        ),
      )
    case 'order_delivery_changed':
      return sentence(
        t,
        entry,
        orderChange(
          t,
          'delivery',
          p.fromExpectedDelivery ? calendarWeek(p.fromExpectedDelivery) : null,
          p.expectedDelivery ? calendarWeek(p.expectedDelivery) : null,
        ),
      )
    // KAN-1265 PR 12 (Anto, 25.12.2026, rulings cc, dd): a booking below the km known before, and the
    // take-over facts changed later. The condition is the car's internal note: only that it changed.
    case 'odometer_below_at_purchase':
      return sentence(
        t,
        entry,
        t(`${K}.takeOver.odometerBelow.${p.earlierOdometerSource === 'valuation' ? 'valuation' : 'recorded'}`, {
          km: p.odometerKm ?? 0,
          earlier: p.earlierOdometerKm ?? 0,
        }),
      )
    case 'key_count_changed':
      return sentence(
        t,
        entry,
        p.fromKeyCount != null
          ? t(`${K}.takeOver.keys.changed`, { from: p.fromKeyCount, to: p.keyCount ?? 0 })
          : t(`${K}.takeOver.keys.set`, { to: p.keyCount ?? 0 }),
      )
    case 'tyres_changed': {
      const tyres = (value: TakeOverTyres) => t(`stockDetail.tyres.${value}`)
      const head =
        p.tyres == null
          ? t(`${K}.takeOver.tyres.removed`)
          : p.fromTyres != null
            ? t(`${K}.takeOver.tyres.changed`, { from: tyres(p.fromTyres), to: tyres(p.tyres) })
            : t(`${K}.takeOver.tyres.set`, { to: tyres(p.tyres) })
      return sentence(t, entry, head)
    }
    case 'take_over_condition_changed':
      return sentence(t, entry, t(`${K}.takeOver.condition`))
    // KAN-1265 PR 13a (ruling qq): «Entwurf verwerfen», the one trace a purchase draft leaves.
    case 'purchase_draft_discarded':
      return sentence(t, entry, t(`${K}.purchaseDraft.discarded`))
    // KAN-1694 (FR-I-02b): the contract the trade-in came with was cancelled, and why the car stays.
    case 'origin_contract_cancelled': {
      const keptBecause = p.keptBecause ?? []
      const left = keptBecause.includes('stock_item_delete_left_stock')
      return sentence(
        t,
        entry,
        t(`${K}.originContractCancelled.${left ? 'left' : 'kept'}`, { number: p.contractNumber ?? '—' }),
        keptBecause.map((code) => (KEPT_BECAUSE[code] ? t(`${K}.originContractCancelled.because.${KEPT_BECAUSE[code]}`) : null)),
      )
    }
  }
}

export interface CarHistoryProps {
  stockItemId: string
  locale: string
}

/**
 * KAN-1265 PR 7: the car page's «Verlauf» — every entry Stock records of the car, oldest first, the
 * day in a fixed column: `formatDate` of the instant, the calendar day in the browser's zone
 * (`ui-formats.md`); a booking's purchase date is date-only (`formatDateOnly`). The last block of the Details tab,
 * also for a car that left stock; never in present mode (the caller). Nothing while it loads or when
 * the read fails or is refused (no claim either way), and nothing for an empty list — every car
 * has its intake, so none is empty.
 */
export function CarHistory({ stockItemId, locale }: CarHistoryProps) {
  const { t } = useTranslation()
  const query = useQuery({
    queryKey: stockItemHistoryKey(stockItemId),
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
