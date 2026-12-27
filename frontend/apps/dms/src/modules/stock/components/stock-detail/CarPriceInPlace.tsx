// KAN-1265 PR 3 (ADR-380 (6); the design board's «Fahrzeug · preis-setzen»):
// the sale price set in place on the car page — a card of its own between the
// hero and the open points, opened by the hero's «Preis ändern» and by the open
// point's «Verkaufspreis setzen». It sends the same PATCH the Details tab's
// Effektivpreis editor sends (`effectivePrice`, If-Match) and asks about an odd
// price as that editor does (KAN-920, `pricePlausibility.ts`), in place: a
// sentence and a tick, never a refusal. PR 4: on a bought car the margin at the
// typed price beside the buttons, the server's (KAN-1327; `GET …/margin`), and the
// board's amber line when the price is below the cost basis — saving still goes.
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import { Anchor, Button, Card, Checkbox, Group, Stack } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import type { TFunction } from 'i18next'
import { ChfInput, purple, semantic, typography } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import { apiRefusalText, isStaleVersion } from '../../../../shared/apiRefusal'
import { formatCurrencyChf } from '../../../../shared/format'
import {
  judgePrice,
  PLAUSIBLE_CEILING_CHF,
  PLAUSIBLE_FLOOR_CHF,
  priceReference,
  type PriceReferenceKind,
} from '../../pricePlausibility'
import { purchaseBooked } from '../stockRowMenu'
import { isLoss, marginParts, useMarginFiguresShown } from './carMargin'
import type { StockItemMarginRead, StockItemRead } from '../../../../api/types'

/** How long the typed amount rests before its margin is asked (the board: live as the user types). */
export const MARGIN_PREVIEW_DEBOUNCE_MS = 300

export interface CarPriceInPlaceProps {
  item: StockItemRead
  /** The page's own save (If-Match on the item's version). */
  /** A price, or null to remove it (ruling ccc). */
  onSave: (patch: { effectivePrice: string | null }) => Promise<void>
  /** Re-reads the item after a stale If-Match. */
  onReload: () => void
  /** Closes the card: «Abbrechen», Escape, and after a save. */
  onClose: () => void
  /** Bumped when an opener is pressed while the card is open: the field takes the focus, the draft stays. */
  focusRequest?: number
}

/** What the price is compared with, in the board's order: the cost basis (PR 4, the server's),
 * the list price, then the valuation reference («die Bewertung»). The purchase price stays a
 * candidate after the list price (a reader shown it is shown the cost basis too since the looser
 * setting decides, KAN-872 Q2; kept for a read whose cost basis is not known yet); a market value
 * from auto-i-dat is not on the read. */
function reference(item: StockItemRead) {
  const candidates: Array<[PriceReferenceKind, string | null | undefined]> = [
    ['costBasis', item.costBasis],
    ['listPrice', item.listPrice],
    ['purchasePrice', item.purchasePrice],
    ['valuation', item.valuationRefAmount],
  ]
  return priceReference(candidates)
}

/** The board's sentence for a price far from what the car is worth, or null when it is plausible. */
function oddPriceText(t: TFunction, price: number, item: StockItemRead): string | null {
  const verdict = judgePrice(price, reference(item))
  if (verdict.plausible) return null
  if (verdict.reference == null) {
    return t('stockDetail.priceInPlace.odd.outsideRange', {
      floor: formatCurrencyChf(PLAUSIBLE_FLOOR_CHF),
      ceiling: formatCurrencyChf(PLAUSIBLE_CEILING_CHF),
    })
  }
  // Implausible against a reference is either more than three times it or less than a third.
  const direction = price > verdict.reference.amount ? 'tooHigh' : 'tooLow'
  return t(`stockDetail.priceInPlace.odd.${direction}.${verdict.reference.kind}`, {
    reference: formatCurrencyChf(verdict.reference.amount),
  })
}

export function CarPriceInPlace({ item, onSave, onReload, onClose, focusRequest }: CarPriceInPlaceProps) {
  const { t } = useTranslation()
  // The kit's ChfInput takes no ref: the field is found inside its wrapper.
  const fieldBoxRef = useRef<HTMLDivElement>(null)
  // Focus goes back where it came from on close (the opener, or the hero's «Preis ändern»
  // once a first price is saved and «Verkaufspreis setzen» is gone).
  const openerRef = useRef<Element | null>(typeof document !== 'undefined' ? document.activeElement : null)
  useEffect(() => {
    if (focusRequest) fieldBoxRef.current?.querySelector('input')?.focus()
  }, [focusRequest])
  // Judged as the card opens (it is mounted afresh each time): a saved price makes it a change.
  const [changing] = useState(item.effectivePrice != null)
  const [amount, setAmount] = useState<string | number>(item.effectivePrice ?? '')
  // A save pressed on an empty, unreadable or non-positive amount: said, nothing sent.
  const [pressedInvalid, setPressedInvalid] = useState(false)
  // A save pressed on the price as it stands: said (the forms rule, KAN-868), nothing sent.
  const [pressedUnchanged, setPressedUnchanged] = useState(false)
  const [confirmed, setConfirmed] = useState(false)
  // KAN-1265 PR 14b (Anto, 27.12.2026, ruling ccc): «Verkaufspreis entfernen» asks once, here in the card.
  const [askingRemove, setAskingRemove] = useState(false)
  // A save pressed on an asked-about price without the tick: said, nothing sent.
  const [pressedUnconfirmed, setPressedUnconfirmed] = useState(false)
  const [saving, setSaving] = useState(false)
  const [refusal, setRefusal] = useState<unknown>(null)

  const price = amount === '' ? Number.NaN : Number(amount)
  const valid = Number.isFinite(price) && price > 0
  const unchanged = valid && item.effectivePrice != null && price === Number(item.effectivePrice)
  // One message at a time: the red one replaces the questions.
  const showInvalid = pressedInvalid && !valid
  const showUnchanged = pressedUnchanged && unchanged
  const asks: string[] = []
  const odd = !showInvalid && !unchanged && valid ? oddPriceText(t, price, item) : null
  if (!showInvalid && !unchanged) {
    if (odd) asks.push(odd)
    // KAN-920: a price change on a car a contract reserves is asked about too (the contract keeps its price).
    if (item.reservationState === 'reserved') {
      asks.push(
        item.reservedByContractNumber
          ? t('stockDetail.priceCheck.reservedBy', { contract: item.reservedByContractNumber })
          : t('stockDetail.priceCheck.reservedByUnnamed'),
      )
    }
  }

  const changeAmount = (next: string | number) => {
    setAmount(next)
    setPressedInvalid(false)
    setPressedUnchanged(false)
    // A new amount is a new question: the tick is given again.
    setConfirmed(false)
    setPressedUnconfirmed(false)
  }

  // Never disabled for an incomplete value (the forms rule): a press says what is wrong and sends nothing.
  const save = async (event?: FormEvent) => {
    event?.preventDefault()
    if (saving) return
    setRefusal(null)
    if (!valid) {
      setPressedInvalid(true)
      return
    }
    if (unchanged) {
      setPressedUnchanged(true)
      return
    }
    if (asks.length > 0 && !confirmed) {
      setPressedUnconfirmed(true)
      return
    }
    setSaving(true)
    try {
      await onSave({ effectivePrice: price.toFixed(2) })
    } catch (err) {
      setRefusal(err)
      setSaving(false)
      return
    }
    close()
  }

  const remove = async () => {
    if (saving) return
    setRefusal(null)
    setSaving(true)
    try {
      await onSave({ effectivePrice: null })
    } catch (err) {
      setRefusal(err)
      setSaving(false)
      return
    }
    close()
  }

  const close = () => {
    const opener = openerRef.current
    onClose()
    // After the card is gone: the opener if it is still on the page, else the hero's «Preis ändern».
    setTimeout(() => {
      const back = opener instanceof HTMLElement && opener.isConnected ? opener : document.querySelector<HTMLElement>('[data-car-hero-change-price]')
      back?.focus()
    })
  }

  // Escape cancels, as the inline editor the card replaces does.
  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key === 'Escape' && !saving) {
      event.stopPropagation()
      close()
    }
  }

  // The board shows the margin beside the buttons once the car is bought: the server's
  // (KAN-1327 — the screen never computes it), asked for the typed amount once it
  // rests. A reader without the margin's figures («ohne Preise») gets no line, as the hero.
  const bought = purchaseBooked(item)
  const figuresShown = useMarginFiguresShown(item)
  const showsMargin = bought && figuresShown
  const typed = valid ? price.toFixed(2) : null
  const [asked] = useDebouncedValue(typed, MARGIN_PREVIEW_DEBOUNCE_MS)
  const preview = useQuery({
    queryKey: ['stock-item', item.id, 'margin', asked],
    queryFn: () => api.get<StockItemMarginRead>(`/inventory/stock-items/${item.id}/margin?price=${asked}`),
    enabled: showsMargin && item.costBasis != null && asked != null,
  })
  // Only the answer for the amount in the field counts: an older one is not this price's margin.
  const answered = preview.isSuccess && asked === typed ? preview.data : null
  const margin = answered ? marginParts(answered) : null
  const loss = answered != null && isLoss(answered)
  // «Zum Vergleich»: the same reference the odd-price question uses.
  const ref = reference(item)
  let beside: string | null = null
  if (!bought) {
    beside = [
      // Said only to a reader who will see the margin once the car is bought.
      figuresShown ? t('stockDetail.priceInPlace.marginLater') : null,
      ref != null ? t(`stockDetail.priceInPlace.compare.${ref.kind}`, { price: formatCurrencyChf(ref.amount) }) : null,
    ]
      .filter(Boolean)
      .join(' ') || null
  } else if (showsMargin && item.costBasis != null) {
    const costBasis = formatCurrencyChf(item.costBasis)
    beside = margin
      ? t('stockDetail.priceInPlace.margin', margin)
      : // Answered without a margin (the cost basis is gone since the car was read): no promise it is coming.
        answered
        ? null
        : t('stockDetail.priceInPlace.marginPending', { costBasis })
  }

  return (
    <Card
      component="section"
      aria-label={t('stockDetail.hero.price.caption')}
      data-testid="car-price-in-place"
      withBorder
      radius="lg"
      shadow="sm"
      padding="lg"
      style={{ borderColor: purple[3] }}
    >
      <form onSubmit={(event) => void save(event)} onKeyDown={onKeyDown} noValidate>
        <Stack gap="sm">
          <h2
            style={{
              margin: 0,
              fontSize: typography.sectionTitle.size,
              fontWeight: typography.sectionTitle.weight,
              letterSpacing: typography.sectionTitle.letterSpacing,
            }}
          >
            {t(changing ? 'stockDetail.priceInPlace.titleChange' : 'stockDetail.priceInPlace.titleSet')}
          </h2>
          <div ref={fieldBoxRef}>
            <ChfInput
              label={t('stockDetail.priceInPlace.field')}
              value={amount}
              onChange={changeAmount}
              autoFocus
              maw={320}
            />
          </div>
          <Group gap="sm" align="center">
            <Button type="submit" variant="filled" loading={saving}>
              {t('stockDetail.priceInPlace.save')}
            </Button>
            <Anchor component="button" type="button" fz="sm" onClick={close}>
              {t('common.cancel')}
            </Anchor>
            {item.effectivePrice != null && !askingRemove && (
              <Anchor component="button" type="button" fz="sm" c="red" onClick={() => setAskingRemove(true)} data-testid="car-price-remove">
                {t('stockDetail.priceInPlace.remove.action')}
              </Anchor>
            )}
            {beside && (
              <span data-testid="car-price-in-place-beside" style={{ fontSize: typography.secondary.size, color: typography.secondary.color }}>
                {beside}
              </span>
            )}
          </Group>
          {askingRemove && (
            <Group gap="sm" align="center" data-testid="car-price-remove-question">
              <span style={{ fontSize: typography.secondary.size }}>{t('stockDetail.priceInPlace.remove.question')}</span>
              <Button variant="default" color="red" size="xs" loading={saving} onClick={() => void remove()}>
                {t('stockDetail.priceInPlace.remove.confirm')}
              </Button>
              <Anchor component="button" type="button" fz="sm" onClick={() => setAskingRemove(false)}>
                {t('stockDetail.priceInPlace.remove.keep')}
              </Anchor>
            </Group>
          )}
          {showInvalid && (
            <div role="alert" style={{ color: semantic.destructive.text, fontSize: typography.secondary.size, fontWeight: 600 }}>
              {t('stockDetail.priceInPlace.notPositive')}
            </div>
          )}
          {showUnchanged && (
            <div role="status" style={{ color: typography.secondary.color, fontSize: typography.secondary.size, fontWeight: 600 }}>
              {t('common.noChanges')}
            </div>
          )}
          {loss && !odd && answered?.margin != null && (
            <div
              role="status"
              data-testid="car-price-in-place-loss"
              style={{ color: semantic.warning.ink, fontSize: typography.secondary.size }}
            >
              {t('stockDetail.priceInPlace.loss', { loss: formatCurrencyChf(answered.margin.replace(/^-/, '')) })}
            </div>
          )}
          {asks.length > 0 && (
            <Stack
              gap="xs"
              p="sm"
              data-testid="car-price-in-place-ask"
              style={{
                backgroundColor: semantic.warning.surface,
                border: `1px solid ${semantic.warning.border}`,
                borderRadius: 'var(--mantine-radius-md)',
              }}
            >
              <div role="status" style={{ color: semantic.warning.ink, fontSize: typography.secondary.size }}>
                {asks.map((line) => (
                  <div key={line}>{line}</div>
                ))}
              </div>
              <Checkbox
                label={t('stockDetail.priceInPlace.confirm')}
                checked={confirmed}
                onChange={(event) => {
                  setConfirmed(event.currentTarget.checked)
                  setPressedUnconfirmed(false)
                }}
                error={pressedUnconfirmed ? t('stockDetail.priceCheck.notConfirmed') : undefined}
              />
            </Stack>
          )}
          {refusal != null && (
            <div role="alert" style={{ color: semantic.destructive.text, fontSize: typography.secondary.size, fontWeight: 600 }}>
              {apiRefusalText(t, refusal, 'stockDetail.priceInPlace.saveFailed')}{' '}
              {isStaleVersion(refusal) && (
                <Anchor
                  component="button"
                  type="button"
                  fz="sm"
                  onClick={() => {
                    setRefusal(null)
                    onReload()
                  }}
                >
                  {t('common.inlineEdit.reload')}
                </Anchor>
              )}
            </div>
          )}
        </Stack>
      </form>
    </Card>
  )
}
