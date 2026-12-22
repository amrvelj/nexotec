// KAN-1265 PR 3 (ADR-380 (6); the design board's «Fahrzeug · preis-setzen»):
// the sale price set in place on the car page — a card of its own between the
// hero and the open points, opened by the hero's «Preis ändern» and by the open
// point's «Verkaufspreis setzen». It sends the same PATCH the Details tab's
// Effektivpreis editor sends (`effectivePrice`, If-Match) and asks about an odd
// price as that editor does (KAN-920, `pricePlausibility.ts`), in place: a
// sentence and a tick, never a refusal.
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import { Anchor, Button, Card, Checkbox, Group, Stack } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import type { TFunction } from 'i18next'
import { ChfInput, purple, semantic, typography } from '@nexotec/ui-kit'
import { apiRefusalText, isStaleVersion } from '../../../../utils/apiRefusal'
import { formatCurrencyChf } from '../../../../utils/format'
import {
  judgePrice,
  PLAUSIBLE_CEILING_CHF,
  PLAUSIBLE_FLOOR_CHF,
  priceReference,
  type PriceReferenceKind,
} from '../../pricePlausibility'
import { purchaseBooked } from '../stockRowMenu'
import type { StockItemRead } from '../../../../api/types'

export interface CarPriceInPlaceProps {
  item: StockItemRead
  /** The page's own save (If-Match on the item's version). */
  onSave: (patch: { effectivePrice: string }) => Promise<void>
  /** Re-reads the item after a stale If-Match. */
  onReload: () => void
  /** Closes the card: «Abbrechen», Escape, and after a save. */
  onClose: () => void
  /** Bumped when an opener is pressed while the card is open: the field takes the focus, the draft stays. */
  focusRequest?: number
}

/** What the price is compared with: the Details tab's Effektivpreis candidates (KAN-920), then the
 * car's valuation reference, as the board falls back to «die Bewertung». The cost basis replaces the
 * purchase price once the server sends it (PR 4); a market value from auto-i-dat is not on the read. */
function reference(item: StockItemRead) {
  const candidates: Array<[PriceReferenceKind, string | null]> = [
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
  if (!showInvalid && !unchanged) {
    const odd = valid ? oddPriceText(t, price, item) : null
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

  // The board shows the margin beside the buttons once the car is bought. Cost basis
  // and margin are the server's (ADR-254, ADR-291) and not on the stock read yet:
  // KAN-1265 PR 4 brings them, so a bought car shows no line here until then — the
  // screen never computes them.
  const bought = purchaseBooked(item)
  // «Zum Vergleich»: the same reference the odd-price question uses.
  const ref = reference(item)
  const beside = bought
    ? null
    : [
        t('stockDetail.priceInPlace.marginLater'),
        ref != null ? t(`stockDetail.priceInPlace.compare.${ref.kind}`, { price: formatCurrencyChf(ref.amount) }) : null,
      ]
        .filter(Boolean)
        .join(' ')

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
            {beside && (
              <span data-testid="car-price-in-place-beside" style={{ fontSize: typography.secondary.size, color: typography.secondary.color }}>
                {beside}
              </span>
            )}
          </Group>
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
