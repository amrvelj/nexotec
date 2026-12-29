// KAN-1265 (ADR-380 (8); Anto's ruling of 21.12.2026): what the car still
// needs, under the car page's top and above its tabs, each point with its
// step — in the kit's OpenPointsBox, which folds (the choice kept per user).
import { useState, type ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import type { TFunction } from 'i18next'
import { Anchor } from '@mantine/core'
import { Badge, OpenPointsBox, OpenPointsDone, OpenPointsNote, semantic, spacing, typography, type OpenPoint, type OpenPointAction } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import { LIVE_QUERY } from '../../../../api/queryClient'
import { apiRefusalText, asksToReload } from '../../../../shared/apiRefusal'
import { calendarWeek, formatDate, formatDateOnly, todayLocalIsoDate } from '../../../../shared/format'
import { purchaseBooked } from '../stockRowMenu'
import { draftStartedLine } from './purchaseDraftLine'
import { blockingConditionLabel, blockingConditionText } from './blockingConditionText'
import { isTradeInStockItem } from './tradeIn'
import { useChannelPublishing } from './useChannelPublishing'
import { useNotForListing } from './useNotForListing'
import { useOpenPointsFold } from './useOpenPointsFold'
import type { MediaRead, PublishingRead, StockItemRead } from '../../../../api/types'

interface ListingChip {
  key: string
  /** The check's own code where the field alone does not tell its sentence (KAN-1665). */
  code?: string | null
  label: string
  met: boolean
}

/** The board's order of the chips (`needs`: Verkaufspreis, Fotos, Aussenfarbe, Karosserie,
 * Kilometerstand, Erstinverkehrsetzung), by the server's field names; any other check
 * follows in the server's order. */
const BOARD_CHIP_ORDER = ['Preis', 'Bilder', 'Aussenfarbe', 'Aufbau', 'Kilometer', 'InvSetzJahr']

function boardRank(field: string): number {
  const rank = BOARD_CHIP_ORDER.indexOf(field)
  return rank < 0 ? BOARD_CHIP_ORDER.length : rank
}

/**
 * The «Nicht publiziert» chips (KAN-1265 PR 5): every check the listing makes, met or
 * not (its unmet ones are exactly `blockingConditions`), in the board's order. A new
 * car, which AutoScout24 takes without a first registration (no such check), says so
 * where that check would stand, as the board does.
 */
function listingChips(t: TFunction, item: StockItemRead, listing: PublishingRead): ListingChip[] {
  const checks = listing.listingChecks ?? []
  const ordered = [...checks].sort((a, b) => boardRank(a.field) - boardRank(b.field))
  const chips: ListingChip[] = ordered.map((c) => ({ key: c.field, code: c.code, label: blockingConditionLabel(t, c.field), met: c.met }))
  if (item.condition === 'new' && !checks.some((c) => c.field === 'InvSetzJahr')) {
    const after = chips.findIndex((c) => c.key === 'Kilometer')
    chips.splice(after < 0 ? chips.length : after + 1, 0, {
      key: 'newCarNoFirstRegistration',
      label: t('stockDetail.openPoints.notPublished.newCarNoFirstRegistration'),
      met: true,
    })
  }
  return chips
}

/**
 * KAN-1265 PR 9a-2 (the board): «Nicht eingekauft»'s line on an ordered car — «Bestellt bei AMAG
 * Import AG am 03.11.2026, Liefertermin KW 4. Wenn der Wagen kommt: …», only the parts known; null
 * while the car carries no order fact (today's line stands).
 */
function orderLine(t: TFunction, item: StockItemRead, locale: string): string | null {
  const K = 'stockDetail.openPoints.notBought.ordered'
  const supplier = item.orderedFromContactId != null ? item.orderedFromLabel : null
  const date = item.orderDate ? formatDateOnly(item.orderDate, locale) : null
  const ordered = supplier
    ? date
      ? t(`${K}.supplierOnDate`, { supplier, date })
      : t(`${K}.supplier`, { supplier })
    : date
      ? t(`${K}.onDate`, { date })
      : null
  const week = item.expectedDelivery ? calendarWeek(item.expectedDelivery) : null
  const facts = week ? (ordered ? t(`${K}.withDelivery`, { ordered, week }) : t(`${K}.delivery`, { week })) : ordered
  return facts ? t(`${K}.line`, { facts }) : null
}

export interface CarOpenPointsProps {
  item: StockItemRead
  locale: string
  /** «Einkauf erfassen»: the row menu's own action; absent for a role that may
   * not book it, or where the menu disables it (ADR-400 (3)). */
  recordPurchase?: OpenPointAction
  /** «Verkaufspreis setzen» (opens the price in place); absent for a role that may not write the price. */
  onSetPrice?: () => void
  /** «Fotos hinzufügen» — the tab that holds the photos; absent for a role that may not add them. */
  onAddPhotos?: () => void
  /** «Inserat öffnen» — «Fotos & Inserat», the tab that says why the last transfer failed (every role sees it). */
  onOpenPublishing?: () => void
  /** Whether the role may publish (`marketplace_publishing`): the publish step, «Nicht inserieren» and its «Rückgängig». */
  canPublish: boolean
  /** Re-reads the car after a stale If-Match («Neu laden»). */
  onReload: () => void
  /** «Offerte erstellen» once nothing is open (`loading` while a deal, offer or
   * contract, is being created); absent where it may not be taken. */
  createOffer?: OpenPointAction
  /** The price card is open above the box: its save is the one filled button (the board), every step goes outline. */
  editing?: boolean
  /** KAN-1265 PR 13b (ruling tt): «Entwurf verwerfen» under «Einkauf begonnen von …» (the page asks first);
   * absent without a draft, or where «Einkauf erfassen» is not offered. */
  onDiscardDraft?: () => void
}

/**
 * The points, always in this order: «Nicht eingekauft», «Kein
 * Verkaufspreis», «Keine Fotos», «Nicht publiziert». A point is claimed only
 * from a read that answered: while the photos or the listing are on their
 * way, neither the box nor the «Keine offenen Punkte» line shows; a refused
 * read (no sales module: 404) claims nothing, so it never ends in that line.
 * «Nicht inserieren» chosen (KAN-1265 PR 6) closes «Nicht publiziert»; its line follows the
 * box (or precedes the green line), from the car's own read.
 */
export function CarOpenPoints({ item, locale, recordPurchase, onSetPrice, onAddPhotos, onOpenPublishing, canPublish, onReload, createOffer, editing = false, onDiscardDraft }: CarOpenPointsProps) {
  const { t } = useTranslation()
  const fold = useOpenPointsFold()
  // The hero's and the Publikation tab's own reads (one cache each).
  const mediaQuery = useQuery({
    queryKey: ['stock-item', item.id, 'media'],
    queryFn: () => api.get<MediaRead[]>(`/inventory/stock-items/${item.id}/media`),
  })
  const publishingQuery = useQuery({
    queryKey: ['stock-item', item.id, 'publishing', 'autoscout24'],
    queryFn: () => api.get<PublishingRead>(`/inventory/stock-items/${item.id}/publishing/autoscout24`),
    ...LIVE_QUERY,
  })
  const { publish } = useChannelPublishing(item.id)
  const [publishing, setPublishing] = useState(false)
  const [pressedEarly, setPressedEarly] = useState(false)
  const [publishError, setPublishError] = useState<string | null>(null)
  const notForListing = useNotForListing(item)

  // A car that has left stock has nothing left to do here: no box, no green line.
  if (item.leftStockAt != null) return null
  if (mediaQuery.isPending || publishingQuery.isPending) return null

  const listing = publishingQuery.data
  const blocking = listing?.blockingConditions ?? []
  const points: OpenPoint[] = []

  if (!purchaseBooked(item)) {
    // Only what the read carries: the trade-in's contact name is not on it yet (KAN-1265 PR 8).
    const takenIn = !isTradeInStockItem(item) && item.condition === 'used'
    const ordered = orderLine(t, item, locale)
    const why =
      ordered ?? (takenIn ? t('stockDetail.openPoints.notBought.takenIn', { date: formatDate(item.createdAt, locale) }) : undefined)
    // KAN-1265 PR 13b (rulings rr, tt): a purchase begun and left — who began it and when, above the step
    // «Einkauf weiter erfassen» (the page's label), with «Entwurf verwerfen» beside it.
    const draft = item.purchaseDraft ?? null
    points.push({
      id: 'notBought',
      title: t('stockDetail.openPoints.notBought.title'),
      description: why,
      content: draft && (
        <>
          <div data-purchase-draft-line="" style={{ fontSize: typography.secondary.size }}>
            {draftStartedLine(t, draft, locale)}
          </div>
          {onDiscardDraft && (
            <div>
              <Anchor component="button" type="button" fz="sm" fw={600} onClick={onDiscardDraft}>
                {t('stockDetail.purchase.draft.discard')}
              </Anchor>
            </div>
          )}
        </>
      ),
      action: recordPurchase,
    })
  }
  if (item.effectivePrice == null) {
    points.push({
      id: 'noPrice',
      title: t('stockDetail.openPoints.noPrice.title'),
      description: t('stockDetail.openPoints.noPrice.description'),
      // KAN-1265 PR 3: the step opens the price in place, above this box.
      action: onSetPrice && { label: t('stockDetail.openPoints.noPrice.step'), onClick: onSetPrice },
    })
  }
  if (mediaQuery.isSuccess && Array.isArray(mediaQuery.data) && mediaQuery.data.length === 0) {
    points.push({
      id: 'noPhotos',
      title: t('stockDetail.openPoints.noPhotos.title'),
      description: t('stockDetail.openPoints.noPhotos.description'),
      action: onAddPhotos && { label: t('stockDetail.openPoints.noPhotos.step'), onClick: onAddPhotos },
    })
  }
  // KAN-1265 PR 6: «Nicht inserieren» chosen — the point is done (the board: `wPub: !published && !skipped`).
  const notForListingChosen = item.notForListingAt != null
  if (listing && listing.state !== 'published' && !notForListingChosen) {
    const pressPublish = async () => {
      setPublishError(null)
      // Never disabled: an early press says what is missing and sends nothing.
      if (blocking.length > 0) {
        setPressedEarly(true)
        return
      }
      setPublishing(true)
      try {
        await publish('autoscout24')
      } catch (err) {
        setPublishError(apiRefusalText(t, err, 'stockDetail.publishing.publishError'))
      } finally {
        setPublishing(false)
      }
    }
    const chips = listingChips(t, item, listing)
    const message = pressedEarly && blocking.length > 0
      ? t('stockDetail.openPoints.notPublished.notYet', { count: blocking.length, list: blocking.map((c) => blockingConditionLabel(t, c.field)).join(', ') })
      : publishError
    points.push({
      id: 'notPublished',
      title: t('stockDetail.openPoints.notPublished.title'),
      // KAN-1264 (ADR-380 (6)): an unbought car may be listed; the board says so.
      description: purchaseBooked(item) ? undefined : t('stockDetail.openPoints.notPublished.beforePurchase'),
      content: (
        <>
          {chips.length > 0 && (
            // The listing's checks in the board's words, translated (the marketplace's
            // field is the key, ADR-062), in the board's order: ✓ met (green), ✗ missing
            // (red, the Publikation tab's sentence on hover).
            <ul
              aria-label={t('stockDetail.openPoints.notPublished.conditions')}
              style={{ listStyle: 'none', margin: 0, padding: 0, display: 'flex', flexWrap: 'wrap', gap: spacing.xs }}
            >
              {chips.map((chip, index) => (
                <li key={`${chip.key}-${index}`} title={chip.met ? undefined : blockingConditionText(t, chip.key, chip.code)}>
                  <Badge tone={chip.met ? 'success' : 'destructive'}>{`${chip.met ? '✓' : '✗'} ${chip.label}`}</Badge>
                </li>
              ))}
            </ul>
          )}
          {message && (
            <div role="alert" style={{ color: semantic.destructive.text, fontSize: typography.secondary.size, fontWeight: 600 }}>
              {message}
            </div>
          )}
          {notForListing.refusal != null && <NotForListingRefusal refusal={notForListing.refusal} onReload={() => { notForListing.clearRefusal(); onReload() }} />}
          {canPublish && (
            // The board's link beside the step: one choice for every listing (Anto, 22.12.2026).
            <div>
              <Anchor component="button" type="button" fz="sm" fw={600} onClick={() => void notForListing.mark()}>
                {t('stockDetail.openPoints.notForListing.mark')}
              </Anchor>
            </div>
          )}
        </>
      ),
      action: canPublish
        ? { label: t('stockDetail.publishing.publishTo', { channel: 'AutoScout24' }), onClick: () => void pressPublish(), loading: publishing }
        : undefined,
    })
  }

  if (listing && listing.state === 'published' && listing.transmissionStatus === 'failed') {
    // Meant to be on AutoScout24, but the last transfer failed (no connection,
    // our own check of the feed, a delivery error being retried): not «bereit
    // für den Verkauf». An earlier transfer may still be live, so the point says
    // only what is known; the reason is the Publikation tab's.
    points.push({
      id: 'publishFailed',
      title: t('stockDetail.openPoints.publishFailed.title'),
      description: t('stockDetail.openPoints.publishFailed.description'),
      action: onOpenPublishing && { label: t('stockDetail.openPoints.publishFailed.step'), onClick: onOpenPublishing },
    })
  }

  // The board's order: the box, the «Wird nicht inseriert» line, the green line.
  const chosenLine = notForListingChosen && (
    <NotForListingNote item={item} locale={locale} onUndo={canPublish ? () => void notForListing.undo() : undefined}>
      {notForListing.refusal != null && <NotForListingRefusal refusal={notForListing.refusal} onReload={() => { notForListing.clearRefusal(); onReload() }} />}
    </NotForListingNote>
  )
  if (points.length === 0) {
    if (!mediaQuery.isSuccess || !publishingQuery.isSuccess) return chosenLine || null
    return (
      <>
        {chosenLine}
        <OpenPointsDone text={t('stockDetail.openPoints.none')} action={createOffer} noFilledStep={editing} />
      </>
    )
  }
  return (
    <>
      <OpenPointsBox
        title={t('stockDetail.openPoints.title', { count: points.length })}
        open={fold.open}
        onToggle={fold.toggle}
        toggleLabel={t(fold.open ? 'stockDetail.openPoints.fold' : 'stockDetail.openPoints.unfold')}
        points={points}
        noFilledStep={editing}
      />
      {chosenLine}
    </>
  )
}

/** «Wird nicht inseriert (Peter Keller, heute).» with «Rückgängig» for a role that may publish: the kit's
 * `OpenPointsNote`, inside the `data-not-for-listing` hook the page's tests find it by. */
function NotForListingNote({ item, locale, onUndo, children }: { item: StockItemRead; locale: string; onUndo?: () => void; children?: ReactNode }) {
  const { t } = useTranslation()
  const at = item.notForListingAt as string
  const when = todayLocalIsoDate(new Date(at)) === todayLocalIsoDate() ? t('stockDetail.openPoints.notForListing.today') : formatDate(at, locale)
  const name = item.notForListingByLabel
  return (
    <div data-not-for-listing>
      <OpenPointsNote
        text={name ? t('stockDetail.openPoints.notForListing.line', { name, when }) : t('stockDetail.openPoints.notForListing.lineNoName', { when })}
        link={onUndo && { label: t('stockDetail.openPoints.notForListing.undo'), onClick: onUndo }}
      >
        {children}
      </OpenPointsNote>
    </div>
  )
}

/** A refused mark or undo in the UI language; a stale version offers «Neu laden» (as the price card does). */
function NotForListingRefusal({ refusal, onReload }: { refusal: unknown; onReload: () => void }) {
  const { t } = useTranslation()
  return (
    <div role="alert" style={{ color: semantic.destructive.text, fontSize: typography.secondary.size, fontWeight: 600 }}>
      {apiRefusalText(t, refusal, 'stockDetail.openPoints.notForListing.failed')}{' '}
      {asksToReload(refusal) && (
        <Anchor component="button" type="button" fz="sm" onClick={onReload}>
          {t('common.inlineEdit.reload')}
        </Anchor>
      )}
    </div>
  )
}
