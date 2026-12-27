// KAN-1265 PR 14b: «Übersicht»'s right column — one card for the car's purchase, open, without a fold.
// A car not bought is «Einkauf · noch offen»: its order (ruling m: the order card is in it; never a
// trade-in's, whose seller is the contract's — ruling c of PR 9a-2), «Einkauf erfassen», and «Kostenbasis
// und Marge gibt es, sobald …» for a reader shown them (ruling f). A bought car is «Einkauf · intern», the
// board's rows in its order (Anto, 27.12.2026, ruling yy): Eingekauft am, the seller with «(MWST-pflichtig)»,
// Einkaufspreis, Nebenkosten, Kostenbasis, Marge — then today's: Fiktiver Vorsteuerabzug, Verrechenbar, the
// take-over facts and «Einkauf stornieren». Every role sees the card; the figures are the server's, as
// withheld for the reader (KAN-872: «—»), the cost basis and margin rows drawn only where
// `useMarginFiguresShown` (the hero's rule). Never under the presentation boundary: the customer's
// «Übersicht» has no right column.
import { useId } from 'react'
import { Anchor, Button, Group, Text } from '@mantine/core'
import { Link } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { KeyValueRow, OverviewCard, semantic, slate, typography } from '@nexotec/ui-kit'
import { calendarWeek, formatCurrencyChf, formatDateOnly } from '../../../../shared/format'
import { purchaseBooked } from '../stockRowMenu'
import { purchasePriceLabelKey } from './purchasePriceLabel'
import { isTradeInStockItem } from './tradeIn'
import { TakeOverFactRows, type TakeOverPatch } from './TakeOverFactRows'
import { orderKnown } from './useCarOrder'
import { isLoss } from './carMargin'
import type { StockItemRead } from '../../../../api/types'

export interface CarPurchaseCardProps {
  item: StockItemRead
  locale: string
  /** Whether the reader is shown cost basis and margin at all (`carMargin.ts::useMarginFiguresShown`). */
  marginFiguresShown: boolean
  /** Whether the role may book the purchase (`stock_acquisition`): the order's and the purchase's actions. */
  canRecordPurchase: boolean
  /** «Einkauf erfassen» — the purchase in place. */
  onStartPurchase?: () => void
  /** «Bestellung erfassen» / «Bestellung ändern». */
  onEditOrder?: () => void
  /** «Einkauf stornieren». */
  onStorno?: () => void
  onSaveTakeOver?: (patch: TakeOverPatch) => Promise<void>
  onReload: () => void
}

const money = (amount: string | null | undefined) => (amount != null ? formatCurrencyChf(Number(amount)) : '—')

export function CarPurchaseCard({
  item,
  locale,
  marginFiguresShown,
  canRecordPurchase,
  onStartPurchase,
  onEditOrder,
  onStorno,
  onSaveTakeOver,
  onReload,
}: CarPurchaseCardProps) {
  const { t } = useTranslation()
  const stornoReasonId = useId()
  const bought = purchaseBooked(item)
  const tradeIn = isTradeInStockItem(item)

  if (!bought) {
    return (
      <section data-testid="car-purchase-card" data-purchase="open" aria-label={t('stockDetail.overview.purchase.titleOpen')}>
        <OverviewCard title={t('stockDetail.overview.purchase.titleOpen')}>
          {!tradeIn && (
            <div data-testid="order-card">
              <KeyValueRow label={t('stockDetail.order.fields.orderedFrom')}>
                {item.orderedFromContactId ? (
                  <Anchor component={Link} to={`/contacts/${item.orderedFromContactId}`} fz="sm">
                    {item.orderedFromLabel ?? '—'}
                  </Anchor>
                ) : (
                  '—'
                )}
              </KeyValueRow>
              <KeyValueRow label={t('stockDetail.order.fields.orderDate')}>{item.orderDate ? formatDateOnly(item.orderDate, locale) : '—'}</KeyValueRow>
              <KeyValueRow label={t('stockDetail.order.fields.expectedDelivery')}>
                {item.expectedDelivery ? t('stockDetail.order.week', { week: calendarWeek(item.expectedDelivery) }) : '—'}
              </KeyValueRow>
              {canRecordPurchase && onEditOrder && (
                <Anchor component="button" type="button" fz="sm" fw={600} mt="sm" onClick={onEditOrder}>
                  {t(orderKnown(item) ? 'stockDetail.order.change' : 'stockDetail.order.record')}
                </Anchor>
              )}
            </div>
          )}
          {/* KAN-1065, KAN-1265 PR 14b: a trade-in's value is what the board's «Einkauf · noch offen» knows of it
              (the board: «Bewertung … CHF …»). */}
          {tradeIn && item.valuationRefAmount != null && (
            <KeyValueRow label={t('stockDetail.overview.purchase.tradeInValue')}>
              <span data-testid="car-purchase-trade-in-value">{formatCurrencyChf(Number(item.valuationRefAmount))}</span>
            </KeyValueRow>
          )}
          <div style={{ marginTop: tradeIn && item.valuationRefAmount == null ? 0 : 12 }}>
            {canRecordPurchase && onStartPurchase ? (
              <Button variant="default" size="xs" onClick={onStartPurchase}>
                {t('stockDetail.purchase.recordButton')}
              </Button>
            ) : (
              <span style={{ color: slate[5], fontSize: typography.secondary.size }}>{t('stockDetail.purchase.notRecorded')}</span>
            )}
          </div>
          {/* With the order, as on main (PR 9a-2): a trade-in has no order, so not its line. */}
          {marginFiguresShown && !tradeIn && (
            <Text size="xs" c="dimmed" mt="sm" style={{ borderTop: `1px solid ${slate[2]}`, paddingTop: 8 }}>
              {t('stockDetail.order.costLater')}
            </Text>
          )}
        </OverviewCard>
      </section>
    )
  }

  const vat = item.supplierIsVatRegistered ?? null
  const sellerLabel = t(item.condition === 'new' && !tradeIn ? 'stockDetail.overview.purchase.supplier' : 'stockDetail.overview.purchase.seller')
  const sellerName = item.supplierContactId ? (
    <Anchor component={Link} to={`/contacts/${item.supplierContactId}`} fz="sm">
      {item.supplierLabel ?? '—'}
    </Anchor>
  ) : (
    (item.supplierLabel ?? '—')
  )
  const marginText =
    item.margin != null
      ? formatCurrencyChf(Number(item.margin))
      : item.effectivePrice == null && item.costBasis != null
        ? t('stockDetail.overview.purchase.marginNoPrice')
        : t('stockDetail.overview.purchase.open')

  return (
    <section data-testid="car-purchase-card" data-purchase="bought" aria-label={t('stockDetail.overview.purchase.titleBought')}>
      <OverviewCard title={t('stockDetail.overview.purchase.titleBought')}>
        <KeyValueRow label={t('stockDetail.overview.purchase.boughtOn')}>{item.purchaseDate ? formatDateOnly(item.purchaseDate, locale) : '—'}</KeyValueRow>
        <KeyValueRow label={sellerLabel}>
          <span data-testid="car-purchase-seller">
            {sellerName}
            {vat != null && (
              <span style={{ marginLeft: 4, color: slate[5], fontWeight: 400 }}>
                {t(vat ? 'stockDetail.overview.purchase.vatRegistered' : 'stockDetail.overview.purchase.notVatRegistered')}
              </span>
            )}
          </span>
        </KeyValueRow>
        {/* KAN-1261, PR 10 (ruling v): the booked price says which number it is — without VAT from a VAT supplier. */}
        <KeyValueRow label={t(purchasePriceLabelKey({ vat, used: item.condition === 'used', tradeIn }))}>
          <span data-testid="car-purchase-price">{money(item.purchasePrice)}</span>
        </KeyValueRow>
        {/* PR 14b-1: every landed-cost line the cost basis adds, the server's sum — «Nebenkosten», never narrowed. */}
        <KeyValueRow label={t('stockDetail.overview.purchase.landedCosts')}>
          <span data-testid="car-purchase-landed-costs">{money(item.landedCostTotal)}</span>
        </KeyValueRow>
        {marginFiguresShown && (
          <>
            <div style={{ borderTop: `1px solid ${slate[3]}`, marginTop: 4 }} />
            <KeyValueRow label={<strong style={{ color: slate[9] }}>{t('stockDetail.overview.purchase.costBasis')}</strong>}>
              <span data-testid="car-purchase-cost-basis" style={{ fontWeight: 700 }}>
                {item.costBasis != null ? formatCurrencyChf(Number(item.costBasis)) : t('stockDetail.overview.purchase.open')}
              </span>
              {/* KAN-1327: the cost basis is incl. VAT; from a VAT supplier the price above is not, so the rows
                  do not add up — the line says why, and never computes the VAT itself. */}
              {vat === true && item.costBasis != null && (
                <div data-testid="car-purchase-cost-basis-vat" style={{ fontSize: typography.meta.size, color: typography.meta.color, fontWeight: 400 }}>
                  {t('stockDetail.overview.purchase.costBasisVatNote')}
                </div>
              )}
            </KeyValueRow>
            <KeyValueRow label={t('stockDetail.overview.purchase.margin')}>
              <span
                data-testid="car-purchase-margin"
                style={{ color: item.margin == null ? typography.meta.color : isLoss(item) ? semantic.destructive.text : semantic.success.text }}
              >
                {marginText}
              </span>
            </KeyValueRow>
          </>
        )}
        <KeyValueRow label={t('stockDetail.purchase.notionalInputTax')}>
          {item.notionalInputTaxApplicable
            ? item.notionalInputTaxAmount != null
              ? formatCurrencyChf(Number(item.notionalInputTaxAmount))
              : item.purchasePrice == null
                ? '—' // withheld with the purchase price (KAN-872 PR-3), not a missing rate
                : t('stockDetail.purchase.notionalInputTaxRateNotConfigured')
            : t('stockDetail.purchase.notionalInputTaxNotApplicable')}
        </KeyValueRow>
        <KeyValueRow label={t('stockDetail.purchase.isInvoiceable')}>{item.isInvoiceable ? t('common.yes') : t('common.no')}</KeyValueRow>
        {/* KAN-1265 PR 12c (rulings dd, ll): what the booking recorded at the take-over, changed per row. */}
        <TakeOverFactRows item={item} canEdit={canRecordPurchase && onSaveTakeOver != null} onSave={onSaveTakeOver ?? (() => Promise.resolve())} onReload={onReload} />
        {/* KAN-146 (FR-I-05): an action, not a field — on a car that has left stock it stays visible,
            disabled, and says why (ADR-061). */}
        {canRecordPurchase && onStorno && (
          <Group gap="sm" mt="sm" wrap="nowrap" align="flex-start">
            <Button
              variant="default"
              size="xs"
              color="red"
              disabled={item.leftStockAt != null}
              aria-describedby={item.leftStockAt != null ? stornoReasonId : undefined}
              onClick={onStorno}
              style={{ flexShrink: 0 }}
            >
              {t('stockDetail.purchase.storno.button')}
            </Button>
            {item.leftStockAt != null && (
              <Text id={stornoReasonId} size="sm" c="dimmed">
                {t('stockDetail.purchase.storno.leftStock')}
              </Text>
            )}
          </Group>
        )}
        <span style={{ marginTop: 8, fontSize: typography.meta.size, color: slate[4] }}>{t('stockDetail.hero.price.internal')}</span>
      </OverviewCard>
    </section>
  )
}
