import { useEffect, useId, useState } from 'react'
import { Anchor, Button, Group, Text } from '@mantine/core'
import { EmptyFieldLabel, FieldLabel, InlineEditField, KeyValueRow, OverviewCard, ProgressiveDisclosure, SpecGrid, chfInlineEditor, semantic, slate, typography } from '@nexotec/ui-kit'
import { ConfigurationPaidExtras, HostConfigurationCard, hasPaidExtras } from '../../../vehicle'
import { useTranslation } from 'react-i18next'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../../../api/client'
import { useInlineEditRefusal } from '../../../../shared/useInlineEditRefusal'
import { isStaleVersion } from '../../../../shared/apiRefusal'
import { calendarWeek, formatCurrencyChf, formatDateOnly, formatKilometres, formatNumber } from '../../../../shared/format'
import { isChassisNumber } from '../../../../shared/vin'
import { MileageInlineEditor } from '../../../../shared/MileageField'
import { useLastKnownMileage } from '../../../../shared/useLastKnownMileage'
import { MileageRefused, parseMileage } from '../../../../shared/mileage'
import { AgeingDot } from '../AgeingDot'
import { AttachConfigurationButton } from './AttachConfigurationButton'
import { useAttachConfiguration } from './useAttachConfiguration'
import { PurchaseStornoDialog } from './PurchaseStornoDialog'
import { Link } from 'react-router-dom'
import { useStockConfigurationEditor } from './useStockConfigurationEditor'
import { purchasePriceLabelKey } from './purchasePriceLabel'
import { usePriceConfirmation } from './usePriceConfirmation'
import { priceReference, type PriceReferenceKind } from '../../pricePlausibility'
import type { ConfigurationRead, StockItemRead, VehicleMdmDetailRead } from '../../../../api/types'
import { isTradeInStockItem } from './tradeIn'
import { useCarReadings } from './useCarReadings'
import { useUsedCarFacts } from './useUsedCarFacts'
import { purchaseBooked } from '../stockRowMenu'
import { OrderDialog } from './OrderDialog'
import { TakeOverFactRows, type TakeOverPatch } from './TakeOverFactRows'
import { orderKnown, useCarOrder } from './useCarOrder'

import { DETAILS_ACTION_PART, type DetailsTabAction, type DetailsTabPart } from './detailsTabPart'

export type { DetailsTabAction, DetailsTabPart }

interface DetailsTabProps {
  /** Which of the two tabs this draws (KAN-1265 PR 14). */
  part: DetailsTabPart
  item: StockItemRead
  locale: string
  onSaveField: (patch: Record<string, unknown>) => Promise<void>
  /** KAN-1265 PR 12c (ruling ll): saves one take-over fact of a bought car (`PATCH …/take-over`). Without it
   * the «Einkauf» card's keys, tyres and condition are read-only. */
  onSaveTakeOver?: (patch: TakeOverPatch) => Promise<void>
  onReload: () => void
  /** KAN-1263: whether the user's role may write the stock item (`stock_items`) —
   * the used car's facts and the internal remark show their pencil only then. */
  canEditStockItem?: boolean
  /** KAN-430: whether the user's role may book the purchase
   * (`stock_acquisition`). Hidden when not; the stock detail passes the
   * session's answer. */
  canRecordPurchase?: boolean
  /** KAN-1265 PR 9a-2 (ruling f): whether the reader is shown cost basis and margin at all
   * (`carMargin.ts::useMarginFiguresShown`, the stock detail's answer) — the order card's
   * «Kostenbasis und Marge gibt es, sobald …» only then. */
  marginFiguresShown?: boolean
  /** KAN-430: whether the user's role may link a configuration
   * (`stock_items` and `configurations`); without, the card only says one is
   * missing. */
  canAttachConfiguration?: boolean
  /** KAN-510: whether the user's role may write configurations
   * (`configurations`) — «Konfiguration bearbeiten» on the card. Hidden when not. */
  canEditConfiguration?: boolean
  /** KAN-557: whether the user may «VIN korrigieren» (`stock_vin_correction`,
   * the dealer manager). On a car with a vehicle-mdm record the configurator
   * hands a changed VIN to that action; without it the VIN is read-only there. */
  canCorrectVin?: boolean
  /** KAN-211 (ADR-123): whether this user may «Neu laden» the car's
   * catalogue details — a dealer manager or platform staff; the stock
   * detail passes the session's answer, the API refuses anyone else. */
  canReloadCatalogueDetails?: boolean
  /** KAN-146: the stock item after «Einkauf stornieren» reversed its
   * purchase. Offered beside a booked purchase to the same role that books it
   * (`canRecordPurchase`). */
  onPurchaseStornoed?: (updated: StockItemRead) => void
  /** KAN-571: an action the stock row menu asked for (the header's overflow,
   * or the Stock list through the router state) whose dialog or configurator
   * lives on this tab. It runs once; `onRequestedActionHandled` clears it. An
   * action this car or role does not allow (a hand-made router state) is
   * dropped, as the menu would never offer it. */
  requestedAction?: DetailsTabAction | null
  onRequestedActionHandled?: () => void
  /** KAN-1265 PR 10: «Einkauf erfassen» — the car page shows the purchase in place of its tabs. */
  onStartPurchase?: () => void
}

/** KAN-920: a price edit stopped on screen — its sentence is said at the field. */
class PriceEditStopped extends Error {
  readonly text: string
  constructor(text: string) {
    super(text)
    this.text = text
  }
}

/**
 * The car page's «Übersicht» and «Technik & Ausstattung» (KAN-1265 PR 14a; Anto, 21.12.2026), drawn by `part`:
 * the overview holds the headline and facts, an ordered car's «Bestellte Konfiguration», the commercial and
 * identity cards, the order and «Einkauf»; the technical part the configuration with its technical data. The
 * photos, listings and equipment are the other tabs'.
 */
// KAN-168: the price editors open grouped, with CHF (CHF 42'500), never on the raw 42500.00.
// KAN-920: no `min` — it turned «-500» silently into CHF 0.00; a price at or
// below zero is said at the field instead (and refused by the server, 422).
const chfEditor = chfInlineEditor()

export function DetailsTab({
  part,
  item,
  locale,
  onSaveField,
  onSaveTakeOver,
  onReload,
  canEditStockItem = true,
  canRecordPurchase = true,
  marginFiguresShown = false,
  canAttachConfiguration = true,
  canEditConfiguration = true,
  canCorrectVin = false,
  canReloadCatalogueDetails = false,
  onPurchaseStornoed,
  requestedAction = null,
  onRequestedActionHandled,
  onStartPurchase,
}: DetailsTabProps) {
  const { t } = useTranslation()
  const { describeError: describeRefusal, reloadLabel } = useInlineEditRefusal()
  const describeError = (err: unknown) => (err instanceof PriceEditStopped ? err.text : describeRefusal(err))
  const priceConfirmation = usePriceConfirmation()
  // KAN-920 (Anto, 2026-12-03, Q1): a list or effective price far from the
  // car's list or purchase price, or on a car a contract reserves, is asked
  // about — warned, never refused; at or below zero it is said at the field.
  const savePrice = (field: 'listPrice' | 'effectivePrice') => async (raw: string) => {
    if (raw) {
      const price = Number(raw)
      if (!(price > 0)) throw new PriceEditStopped(t('apiRefusal.reasons.price_not_positive'))
      const candidates: Array<[PriceReferenceKind, string | null]> =
        field === 'listPrice'
          ? [['purchasePrice', item.purchasePrice], ['listPrice', item.listPrice]]
          : [['listPrice', item.listPrice], ['purchasePrice', item.purchasePrice]]
      const confirmed = await priceConfirmation.check({
        price,
        reference: priceReference(candidates),
        reservedByContract: item.reservationState === 'reserved' ? (item.reservedByContractNumber ?? '') : null,
      })
      if (!confirmed) throw new PriceEditStopped(t('stockDetail.priceCheck.notConfirmed'))
    }
    await onSaveField({ [field]: raw || null })
  }
  const [stornoDialogOpen, setStornoDialogOpen] = useState(false)
  const [orderDialogOpen, setOrderDialogOpen] = useState(false)
  const saveOrder = useCarOrder(item)
  const stornoReasonId = useId()
  const editConfiguration = useStockConfigurationEditor(item, canCorrectVin)
  // KAN-510 (Anto, 2026-11-02, option A): «Konfiguration bearbeiten» on
  // every stock car, in the pipeline or in stock (not one that has left
  // stock), unless a contract reserves it. Then the change belongs to that
  // contract: the card offers «Vertrag bearbeiten» instead, disabled with the
  // reason. A contract reserves a car as it is signed (`reserve_for_contract`
  // in the confirmation, and the item a signed manual configuration creates),
  // and a signed contract is frozen (ADR-083), so it is cancelled first. A
  // pending contract holds the reservation only while its confirmation runs
  // (or, after a failed one, until the nightly sweep frees it), so the reason
  // names no status.
  const reservedByContract = item.reservationState === 'reserved'
  const onStock = (item.lifecycleStatus === 'pipeline' || item.lifecycleStatus === 'in_stock') && item.leftStockAt == null
  const mayEditConfiguration = canEditConfiguration && onStock && !reservedByContract
  const reservedReasonId = useId()
  const queryClient = useQueryClient()
  const attachConfiguration = useAttachConfiguration(item)

  // KAN-571 — the row menu's actions that open this tab's own dialogs.
  useEffect(() => {
    if (!requestedAction || DETAILS_ACTION_PART[requestedAction] !== part) return
    onRequestedActionHandled?.()
    const booked = purchaseBooked(item)
    const onStockNow = item.leftStockAt == null
    if (requestedAction === 'stornoPurchase' && canRecordPurchase && onPurchaseStornoed && booked && onStockNow) {
      setStornoDialogOpen(true)
    } else if (requestedAction === 'attachConfiguration' && canAttachConfiguration && !item.configurationId) {
      attachConfiguration()
    } else if (requestedAction === 'editConfiguration' && mayEditConfiguration && item.configurationId) {
      const configurationId = item.configurationId
      void queryClient
        .fetchQuery({
          queryKey: ['configuration', configurationId],
          queryFn: () => api.get<ConfigurationRead>(`/configurations/${configurationId}`),
          // KAN-993: the editor writes under this version (If-Match) — read it
          // now, not from a cache up to 30 s old.
          staleTime: 0,
        })
        .then((configuration) => editConfiguration(configuration))
        .catch(() => undefined) // the card says the configuration could not be read
    }
    // Runs once per request; the handlers are recreated on every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [requestedAction])

  // KAN-1065 — a pipeline item's first registration and km come from its
  // configuration or a trade-in's valuation (one reading with the car page's
  // key facts, KAN-1265).
  const { configuration, firstRegistrationDate, odometerKm } = useCarReadings(item)
  // KAN-950: a bought car's record holds its readings; the stock odometer is checked against them too.
  const lastKnownMileage = useLastKnownMileage(item.vehicleId, item.odometerKm)
  // KAN-949: the car's vehicle record is named by its number (F-000004) and opens it — never its
  // raw id. Vehicle's own read, the Vehicle 360's cache key; a refused or failed read still links.
  const vehicleQuery = useQuery({
    queryKey: ['vehicle-mdm', item.vehicleId],
    queryFn: () => api.get<VehicleMdmDetailRead>(`/vehicle-mdm/${item.vehicleId}`),
    enabled: item.vehicleId != null,
    retry: false,
  })
  const shownVin = item.vin ?? item.tradeInVin ?? null
  // KAN-1263: «Letzte MFK», «Vorbesitzer», «Serviceheft lückenlos» (for an Occasion only)
  // and the «Interne Bemerkung» of every car.
  const usedCarFacts = useUsedCarFacts({ item, locale, canEdit: canEditStockItem, onSaveField, onReload })
  const isTradeIn = isTradeInStockItem(item)
  // KAN-1265 PR 9a-2 (Anto, 24.12.2026, ruling c): every car not yet bought carries its order, never a
  // trade-in (its seller comes from the contract).
  const ordered = !purchaseBooked(item) && !isTradeIn
  const headline: { kind: 'effective' | 'list' | 'tradeInValue'; amount: string } | null =
    item.effectivePrice != null
      ? { kind: 'effective', amount: item.effectivePrice }
      : item.listPrice != null
        ? { kind: 'list', amount: item.listPrice }
        : isTradeIn && item.valuationRefAmount != null
          ? { kind: 'tradeInValue', amount: item.valuationRefAmount }
          : null

  // KAN-1265 PR 14: «Technik & Ausstattung» — the configuration, its technical data and its way to the
  // configurator; the header's configuration actions run here (`DETAILS_ACTION_PART`).
  if (part === 'technical') {
    return (
      <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
        {item.configurationId ? (
          // C-F (KAN-10, FR-C-13) — the configuration this pipeline item points at.
          // KAN-459: it carries the technical data, in a spec grid of at most four
          // columns; since KAN-1265 PR 14a on «Technik & Ausstattung».
          <OverviewCard title={t('stockDetail.configuration.title')}>
            {/* KAN-510: «Konfiguration bearbeiten» — the configurator on this
                configuration, in its own mode; the only write is its PATCH.
                Only where `mayEditConfiguration` allows it (above). */}
            <HostConfigurationCard
              configurationId={item.configurationId}
              technicalDataColumns={4}
              onOpenConfigurator={mayEditConfiguration ? (configuration) => editConfiguration(configuration) : undefined}
              openConfiguratorLabel={t('stockDetail.configuration.edit')}
              canReloadCatalogueDetails={canReloadCatalogueDetails}
              // KAN-949: the hero above says the first registration and the mileage; the card
              // does not repeat them (it showed the date a second time, under another name).
              hostShowsRegistrationAndMileage
            />
            {/* An action, not a field: its reason is said (ADR-061). */}
            {canEditConfiguration && onStock && reservedByContract && (
              <Group gap="sm" mt="sm" wrap="nowrap" align="flex-start">
                <Button variant="default" size="xs" disabled aria-describedby={reservedReasonId} style={{ flexShrink: 0 }}>
                  {t('stockDetail.configuration.editContract')}
                </Button>
                <Text id={reservedReasonId} size="sm" c="dimmed">
                  {t('stockDetail.configuration.reservedByContract')}
                </Text>
              </Group>
            )}
          </OverviewCard>
        ) : (
          // KAN-463 — an item the retired hand-typed intake created has no
          // configuration, so no technical data; it is repaired here.
          <OverviewCard title={t('stockDetail.configuration.title')}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 16, flexWrap: 'wrap' }}>
              <span style={{ color: slate[5] }}>{t('stockDetail.configuration.missing')}</span>
              {canAttachConfiguration && <AttachConfigurationButton item={item} />}
            </div>
          </OverviewCard>
        )}
      </div>
    )
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      {/* KAN-923 (Anto, 2026-12-08, option 1): the headline carries its label —
          «Effektivpreis: CHF 24'900.00», and «Effektivpreis: —» before any price.
          KAN-359 (Anto, option A): until a selling price is built, it is the
          list price, captioned as such. KAN-1065 (Anto, 2026-12-08, option A):
          a trade-in with no price shows its trade-in value; one with no
          valuation shows no headline. */}
      {(headline || !isTradeIn) && (
        <div style={{ fontSize: 28, fontWeight: 700 }} data-testid="stock-detail-headline">
          <span style={{ fontSize: 20, fontWeight: 500, color: slate[6] }} data-testid="stock-detail-headline-label">
            {t('stockDetail.headline.label', {
              label: t(
                headline?.kind === 'list'
                  ? 'stockDetail.commercial.listPrice'
                  : headline?.kind === 'tradeInValue'
                    ? 'stockDetail.headline.tradeInValueCaption'
                    : 'stockDetail.commercial.effectivePrice',
              ),
            })}
          </span>{' '}
          {headline ? formatCurrencyChf(Number(headline.amount)) : '—'}
          {headline?.kind === 'effective' && item.listPrice != null && item.listPrice !== item.effectivePrice && (
            <span style={{ marginLeft: 10, fontSize: 16, color: slate[4], textDecoration: 'line-through' }}>
              {formatCurrencyChf(Number(item.listPrice))}
            </span>
          )}
          {headline?.kind === 'list' && (
            <div style={{ fontSize: 13, fontWeight: 400, color: slate[5] }}>{t('stockDetail.headline.listPriceCaption')}</div>
          )}
        </div>
      )}

      <SpecGrid
        columns={4}
        items={[
          { label: t('stockDetail.spec.firstRegistrationDate'), value: firstRegistrationDate ? formatDateOnly(firstRegistrationDate, locale) : '—' },
          // KAN-949: the mileage is said once on the page — here, where it is edited (it was in
          // the hero, again in the commercial card and a third time on the configuration card).
          // It shows what the car is known to have done (the item's own reading, else its
          // configuration's or trade-in valuation's); a save writes the item's own.
          {
            label: t('stockDetail.spec.odometerKm'),
            value: (
              <>
                <InlineEditField
                  value={odometerKm != null ? formatKilometres(odometerKm) : ''}
                  editValue={odometerKm != null ? String(odometerKm) : ''}
                  isEmpty={odometerKm == null}
                  emptyLabel={t('common.notSet')}
                  editLabel={t('common.editField', { field: t('stockDetail.spec.odometerKm') })}
                  emptyAction={t('stockDetail.spec.enterOdometer')}
                  // KAN-950 (Anto, 2026-12-03): the shared mileage field — a «-» or a decimal refused in
                  // place, below the item's current reading saved only once confirmed; empty clears it.
                  renderEditor={(editor) => (
                    <MileageInlineEditor {...editor} lastKnown={lastKnownMileage} ariaLabel={t('stockDetail.spec.odometerKm')} />
                  )}
                  onSave={(v) => {
                    const parsed = parseMileage(v)
                    if (parsed.kind === 'invalid' || parsed.kind === 'tooHigh') return Promise.reject(new MileageRefused())
                    return onSaveField({ odometerKm: parsed.kind === 'km' ? parsed.km : null })
                  }}
                  describeError={(err) => (err instanceof MileageRefused ? t('common.mileage.invalid') : describeError(err))}
                  isConflict={isStaleVersion}
                  onReload={onReload}
                  reloadLabel={reloadLabel}
                />
                {/* KAN-1265 PR 12c (rulings cc, jj, mm): a booking below the km known before is marked here while
                    the car's km stays below it — the server's mark, gone once the km is raised to it or above. */}
                {item.odometerBelowEarlier && (
                  <div
                    data-testid="stock-detail-km-below-earlier"
                    style={{ marginTop: 2, fontSize: typography.meta.size, color: semantic.warning.ink }}
                  >
                    {t(
                      item.odometerBelowEarlier.source === 'valuation'
                        ? 'stockDetail.purchase.takeOver.odometerBelowValuation'
                        : 'stockDetail.purchase.takeOver.odometerBelowRecorded',
                      { km: formatKilometres(item.odometerBelowEarlier.earlierKm) },
                    )}
                  </div>
                )}
              </>
            ),
          },
          // KAN-1055 (PRD-Stock FR-I-14): the days on the lot, on the grid and here, with the
          // ageing colour; «—» for a pipeline car, which has not arrived.
          {
            label: t('stockDetail.spec.daysInStock'),
            value:
              item.daysInStock != null ? (
                <span data-testid="stock-detail-days-in-stock" style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                  {item.ageingBucket && <AgeingDot bucket={item.ageingBucket} />}
                  {formatNumber(item.daysInStock)}
                </span>
              ) : (
                '—'
              ),
          },
          { label: t('stockDetail.spec.stockNumber'), value: item.stockNumber },
          {
            label: t(isChassisNumber(shownVin) ? 'stockDetail.spec.chassisNumber' : 'stockDetail.spec.vin'),
            value:
              item.vin == null && item.tradeInVin ? (
                // KAN-1065: before the purchase the item has no VIN of its own
                // (ADR-045); the contract's trade-in VIN is shown, marked.
                <span data-testid="stock-detail-trade-in-vin">
                  {item.tradeInVin}
                  <span style={{ display: 'block', fontSize: 12, color: slate[5] }}>{t('stockDetail.spec.fromTradeIn')}</span>
                </span>
              ) : item.vin ? (
                item.vin
              ) : (
                // KAN-1123: an absent VIN is the kit's italic empty-field label, as every other empty value.
                <EmptyFieldLabel>{t('common.notSet')}</EmptyFieldLabel>
              ),
          },
          ...usedCarFacts.items,
        ]}
      />
      {usedCarFacts.internalNote}

      {/* KAN-1265 PR 9b (ruling s): an ordered new car's paid extras. PR 14a: on «Übersicht» under the car's facts, as
          drawn; the full «Konfiguration» card is on «Technik & Ausstattung», so the options are said once per tab. */}
      {ordered && item.condition === 'new' && configuration && hasPaidExtras(configuration) && (
        <OverviewCard title={t('stockDetail.orderedConfiguration.title')}>
          <ConfigurationPaidExtras configuration={configuration} listPrice={item.listPrice} />
        </OverviewCard>
      )}

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))', gap: 16 }}>
        <OverviewCard title={t('stockDetail.commercial.title')}>
          <KeyValueRow label={t('stockDetail.commercial.listPrice')}>
            <InlineEditField
              value={item.listPrice != null ? formatCurrencyChf(Number(item.listPrice)) : ''}
              editValue={item.listPrice ?? ''}
              isEmpty={item.listPrice == null}
              emptyLabel={t('common.notSet')}
              editLabel={t('common.editField', { field: t('stockDetail.commercial.listPrice') })}
              // KAN-923: an empty editable price shows its action, never a blank.
              emptyAction={t('stockDetail.commercial.enterPrice')}
              onSave={savePrice('listPrice')}
              renderEditor={chfEditor}
              describeError={describeError}
              isConflict={isStaleVersion}
              onReload={onReload}
              reloadLabel={reloadLabel}
            />
          </KeyValueRow>
          <KeyValueRow label={t('stockDetail.commercial.effectivePrice')}>
            <InlineEditField
              value={item.effectivePrice != null ? formatCurrencyChf(Number(item.effectivePrice)) : ''}
              editValue={item.effectivePrice ?? ''}
              isEmpty={item.effectivePrice == null}
              emptyLabel={t('common.notSet')}
              editLabel={t('common.editField', { field: t('stockDetail.commercial.effectivePrice') })}
              // KAN-923: an empty editable price shows its action, never a blank.
              emptyAction={t('stockDetail.commercial.enterPrice')}
              onSave={savePrice('effectivePrice')}
              renderEditor={chfEditor}
              describeError={describeError}
              isConflict={isStaleVersion}
              onReload={onReload}
              reloadLabel={reloadLabel}
            />
          </KeyValueRow>
        </OverviewCard>

        <OverviewCard title={t('stockDetail.identity.title')}>
          <KeyValueRow label={t('stockDetail.identity.vehicleLabel')}>
            {item.configurationId ? (
              // ADR-117 (2), KAN-556: a configured car is named by its
              // configuration and follows it — changed there, never here.
              // The hint is the kit's info icon (KAN-443), reachable by keyboard and touch.
              <FieldLabel
                label={<span data-testid="vehicle-label-read-only">{item.vehicleLabel}</span>}
                hint={t('stockDetail.identity.vehicleLabelFollowsConfiguration')}
                labels={{ icon: t('common.fieldHintIcon') }}
              />
            ) : (
              <InlineEditField
                value={item.vehicleLabel}
                emptyLabel={t('common.notSet')}
                editLabel={t('common.editField', { field: t('stockDetail.identity.vehicleLabel') })}
                onSave={(v) => onSaveField({ vehicleLabel: v })}
                describeError={describeError}
                isConflict={isStaleVersion}
                onReload={onReload}
                reloadLabel={reloadLabel}
              />
            )}
          </KeyValueRow>
          <KeyValueRow label={t('stockDetail.identity.vehicleNumber')}>
            {item.vehicleId ? (
              <Anchor component={Link} to={`/vehicles/${item.vehicleId}`} fz="sm" data-testid="stock-detail-vehicle-link">
                {vehicleQuery.data?.vehicleNumber ?? t('stockDetail.identity.openVehicle')}
              </Anchor>
            ) : (
              // KAN-1123: an item without a vehicle record reads as the kit's italic empty-field label.
              <EmptyFieldLabel>{t('common.notSet')}</EmptyFieldLabel>
            )}
          </KeyValueRow>
        </OverviewCard>
      </div>

      {ordered && (
        // KAN-1265 PR 9a-2: the board's «Einkauf · noch offen» — the order, «—» for what is not known.
        <div data-testid="order-card">
          <OverviewCard title={t('stockDetail.order.title')}>
            <KeyValueRow label={t('stockDetail.order.fields.orderedFrom')}>
              {item.orderedFromContactId ? (
                <Anchor component={Link} to={`/contacts/${item.orderedFromContactId}`} fz="sm">
                  {item.orderedFromLabel ?? '—'}
                </Anchor>
              ) : (
                '—'
              )}
            </KeyValueRow>
            <KeyValueRow label={t('stockDetail.order.fields.orderDate')}>
              {item.orderDate ? formatDateOnly(item.orderDate, locale) : '—'}
            </KeyValueRow>
            <KeyValueRow label={t('stockDetail.order.fields.expectedDelivery')}>
              {item.expectedDelivery ? t('stockDetail.order.week', { week: calendarWeek(item.expectedDelivery) }) : '—'}
            </KeyValueRow>
            {canRecordPurchase && (
              <Anchor component="button" type="button" fz="sm" fw={600} mt="sm" onClick={() => setOrderDialogOpen(true)}>
                {t(orderKnown(item) ? 'stockDetail.order.change' : 'stockDetail.order.record')}
              </Anchor>
            )}
            {/* Ruling f: only for a reader shown cost basis and margin at all. */}
            {marginFiguresShown && (
              <Text size="xs" c="dimmed" mt="sm">
                {t('stockDetail.order.costLater')}
              </Text>
            )}
          </OverviewCard>
        </div>
      )}

      <ProgressiveDisclosure label={t('stockDetail.purchase.title')}>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          {!purchaseBooked(item) ? (
            canRecordPurchase && onStartPurchase ? (
              <Button variant="default" onClick={onStartPurchase} style={{ alignSelf: 'flex-start' }}>
                {t('stockDetail.purchase.recordButton')}
              </Button>
            ) : (
              <span style={{ color: slate[5] }}>{t('stockDetail.purchase.notRecorded')}</span>
            )
          ) : (
            <OverviewCard title={t('stockDetail.purchase.title')}>
              <KeyValueRow label={t('stockDetail.purchase.fields.supplierName')}>
                {/* KAN-465: the supplier contact's name, linking to it; a booking from before keeps its typed name. */}
                {item.supplierContactId ? (
                  <Anchor component={Link} to={`/contacts/${item.supplierContactId}`} fz="sm">
                    {item.supplierLabel ?? '—'}
                  </Anchor>
                ) : (
                  (item.supplierLabel ?? '—')
                )}
              </KeyValueRow>
              {/* KAN-1261: the booked price says which number it is — without VAT from a VAT
                  supplier — in the words the purchase used (KAN-1265 PR 10, ruling v). */}
              <KeyValueRow
                label={t(
                  purchasePriceLabelKey({
                    vat: item.supplierIsVatRegistered ?? null,
                    used: item.condition === 'used',
                    tradeIn: isTradeIn,
                  }),
                )}
              >
                {/* KAN-872 PR-3: «—» when the reader reads Bestand «ohne Preise». */}
                {item.purchasePrice != null ? formatCurrencyChf(Number(item.purchasePrice)) : '—'}
              </KeyValueRow>
              <KeyValueRow label={t('stockDetail.purchase.fields.purchaseDate')}>
                {item.purchaseDate ? formatDateOnly(item.purchaseDate, locale) : '—'}
              </KeyValueRow>
              <KeyValueRow label={t('stockDetail.purchase.notionalInputTax')}>
                {item.notionalInputTaxApplicable
                  ? item.notionalInputTaxAmount != null
                    ? formatCurrencyChf(Number(item.notionalInputTaxAmount))
                    : item.purchasePrice == null
                      ? '—' // withheld with the purchase price (KAN-872 PR-3), not a missing rate
                      : t('stockDetail.purchase.notionalInputTaxRateNotConfigured')
                  : t('stockDetail.purchase.notionalInputTaxNotApplicable')}
              </KeyValueRow>
              <KeyValueRow label={t('stockDetail.purchase.isInvoiceable')}>
                {item.isInvoiceable ? t('common.yes') : t('common.no')}
              </KeyValueRow>
              {/* KAN-1265 PR 12c (rulings dd, ll): what the booking recorded at the take-over, changed per row. */}
              <TakeOverFactRows
                item={item}
                canEdit={canRecordPurchase && onSaveTakeOver != null}
                onSave={onSaveTakeOver ?? (() => Promise.resolve())}
                onReload={onReload}
              />
              {/* KAN-146 (FR-I-05): an action, not a field — on a car that has
                  left stock it stays visible, disabled, and says why (ADR-061). */}
              {canRecordPurchase && onPurchaseStornoed && (
                <Group gap="sm" mt="sm" wrap="nowrap" align="flex-start">
                  <Button
                    variant="default"
                    size="xs"
                    color="red"
                    disabled={item.leftStockAt != null}
                    aria-describedby={item.leftStockAt != null ? stornoReasonId : undefined}
                    onClick={() => setStornoDialogOpen(true)}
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
            </OverviewCard>
          )}
        </div>
      </ProgressiveDisclosure>

      {onPurchaseStornoed && (
        <PurchaseStornoDialog
          opened={stornoDialogOpen}
          onClose={() => setStornoDialogOpen(false)}
          item={item}
          onStornoed={onPurchaseStornoed}
        />
      )}
      {ordered && canRecordPurchase && (
        <OrderDialog opened={orderDialogOpen} onClose={() => setOrderDialogOpen(false)} order={item} onSave={saveOrder} />
      )}
      {priceConfirmation.dialog}
    </div>
  )
}
