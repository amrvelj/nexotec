import { useEffect, useId, useRef, useState } from 'react'
import { Group, Select, Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { ChfInput, NumberInput, ProgressiveDisclosure } from '@nexotec/ui-kit'
import { asFigure } from '../../../shared/numberEntry'
import { invalidReason, numberFieldError, useDebouncedNumberField } from '../../../shared/useDebouncedNumberField'
import { formatCurrencyChf, formatNumber } from '../../../shared/format'
import type { SalesPricedDealRead } from '../../../api/types'
import { NegativeMarginNotice } from './NegativeMarginNotice'

export interface PriceBuildUpProps {
  /** An offer draft or a pending contract (KAN-67) — the same build-up. */
  deal: SalesPricedDealRead
  /** Each returns its save, if it has one, refusal included (a rejected
   * promise): a field shows a newer server copy only once its own saves have
   * settled, and the server's copy when one is refused (KAN-442). */
  /** Figures go out as decimal strings, never JSON numbers: a number passes
   * through a float and the API refuses it (KAN-827). */
  onDiscountChange: (patch: { discountType: string | null; discountValue: string | null }) => void | Promise<unknown>
  onManualBasePriceChange?: (value: string | null) => void | Promise<unknown>
  /** KAN-288 — told whether a typed figure is still waiting to be saved, so a
   * host that ends the edit (signing a contract) can wait for it. */
  onUnsavedChange?: (unsaved: boolean) => void
  /** KAN-1208 — told whether a field holds a figure it will not save (not yet a number,
   * negative, or a discount above the price): it stays unsaved until corrected or emptied, so
   * a host waiting for `unsaved` must not wait for it. */
  onHeldChange?: (held: boolean) => void
  /** KAN-426 — the offer has a live contract: every input is disabled by its
   * own prop, and a NumberInput shows no steppers (they act on pointer-down,
   * which a disabled fieldset does not stop). */
  disabled?: boolean
  /** KAN-1649 (ADR-104) — without the right to write the deal its base price and discount are lines
   * of the build-up like the others, not inputs. */
  canWrite?: boolean
}

function row(label: string, value: string, opts?: { bold?: boolean; negative?: boolean }) {
  return (
    <Group justify="space-between" py={4}>
      <Text size="sm" c={opts?.bold ? undefined : 'dimmed'} fw={opts?.bold ? 600 : 400}>
        {label}
      </Text>
      <Text size="sm" fw={opts?.bold ? 700 : 500} c={opts?.negative ? 'red' : undefined}>
        {value}
      </Text>
    </Group>
  )
}

/**
 * WP-8 PR-3 — base -> options -> list -> accessories -> total -> discount
 * -> price (FR-S's own level order), confirmed live against the reference
 * prototype's own Preisaufbau tab. The "NUR INTERN — NICHT AUF DEM
 * DOKUMENT" block (margin/cost) is a closed disclosure and rendered only
 * because this whole page is a seller-facing screen — the contact
 * document (PR-7) is built from a completely separate ContentDefinition
 * that never includes these fields at all (see
 * tests/architecture/test_margin_never_in_rendered_document.py).
 */
/** The API's decimal string for a figure the input holds as a number (KAN-827). */
function asDecimalString(value: number | null): string | null {
  return value == null ? null : String(value)
}

/** The most a discount of `type` may be: 100 %, or the price it is taken off — car and
 * accessories (KAN-1328), 0 while the deal has no price: the server refuses an amount then too.
 * Undefined without a discount type. */
function discountMax(type: string, deal: SalesPricedDealRead): number | undefined {
  if (type === 'percent') return 100
  return type === 'amount' ? Number(deal.totalBeforeDiscount ?? 0) : undefined
}

export function PriceBuildUp({ deal, onDiscountChange, onManualBasePriceChange, onUnsavedChange, onHeldChange, disabled = false, canWrite = true }: PriceBuildUpProps) {
  const { t } = useTranslation()

  // KAN-8 — local, debounced state; see useDebouncedNumberField's own
  // docstring for why a NumberInput bound straight to a per-keystroke
  // autosave silently drops digits.
  const [manualBasePrice, setManualBasePrice, manualBasePriceUnsaved, manualBasePriceInvalid, onManualBasePriceBlur] = useDebouncedNumberField(
    deal.manualBasePrice != null ? Number(deal.manualBasePrice) : null,
    deal.id,
    (value) => onManualBasePriceChange?.(asDecimalString(value)),
    undefined,
    deal.version,
    true // KAN-493: never negative (the API's ge=0, KAN-482)
  )
  // KAN-1328 — the discount type picked and not yet saved. A type the figure does not fit
  // (CHF 500 turned into 500 %) is held with the figure, as a figure the field will not save is:
  // the field says why, and the type goes out with the figure that fits it.
  const [picked, setPicked] = useState<{ dealId: string; type: string; sent: boolean } | null>(null)
  const pick = picked?.dealId === deal.id ? picked : null
  const savedType = deal.discountType ?? ''
  const discountType = pick?.type ?? savedType
  const maxDiscount = discountMax(discountType, deal)
  const sendDiscount = (type: string, value: string | null): Promise<unknown> => {
    setPicked({ dealId: deal.id, type, sent: true })
    // Saved or refused, the server's type is the truth again — unless another was picked since.
    const settled = () => setPicked((current) => (current?.sent && current.type === type ? null : current))
    const saving = Promise.resolve(onDiscountChange({ discountType: type || null, discountValue: value }))
    saving.then(settled, settled)
    return saving
  }
  const [discountValue, setDiscountValue, discountValueUnsaved, discountValueInvalid, onDiscountValueBlur] = useDebouncedNumberField(
    deal.discountValue != null ? Number(deal.discountValue) : null,
    deal.id,
    (value) => sendDiscount(discountType, asDecimalString(value)),
    undefined,
    // KAN-478: an older copy never replaces a newer figure.
    deal.version,
    true, // KAN-493: never negative (the API's ge=0, KAN-482)
    maxDiscount // KAN-1328: never more than what it is taken off
  )

  const discountFigure = asFigure(discountValue)
  const typeWaits = pick !== null && !pick.sent
  const pickType = (type: string) => {
    if (type === savedType && !discountValueUnsaved && !pick?.sent) {
      setPicked(null)
      return
    }
    const reason = invalidReason(discountFigure, true, discountMax(type, deal))
    if (reason === 'notANumber' || reason === 'negative') {
      // A discount value that is not yet a number is not sent: the saved one goes with the new
      // type instead (KAN-480 — NaN would arrive as null and clear it), if it fits that type.
      const saved = deal.discountValue ?? null
      if (saved === null || invalidReason(Number(saved), true, discountMax(type, deal)) === null) {
        // The host shows a refusal; here it only must not go unhandled.
        void sendDiscount(type, saved).catch(() => undefined)
        return
      }
    }
    setPicked({ dealId: deal.id, type, sent: false })
  }
  // A picked type goes out as soon as the saved figure fits it: at once as a rule, and for a held
  // one once the price takes the figure in. A figure still unsaved carries the type itself.
  const sendPickedType = useRef<() => void>(() => undefined)
  sendPickedType.current = () => {
    void sendDiscount(discountType, discountFigure === '' ? null : asDecimalString(discountFigure)).catch(() => undefined)
  }
  const pickedTypeFits = typeWaits && !discountValueUnsaved && discountValueInvalid === null
  useEffect(() => {
    if (pickedTypeFits) sendPickedType.current()
  }, [pickedTypeFits])

  // The most the discount may be, as the user reads it. A read-only deal's is not marked.
  const maxText = maxDiscount === undefined ? undefined : discountType === 'percent' ? `${maxDiscount} %` : formatCurrencyChf(maxDiscount)
  const discountError = disabled ? undefined : numberFieldError(t, discountValueInvalid, maxText)
  const discountHeading = useId()
  const unsaved = manualBasePriceUnsaved || discountValueUnsaved || typeWaits
  useEffect(() => {
    onUnsavedChange?.(unsaved)
  }, [unsaved, onUnsavedChange])
  // Unmounting with nothing left to save: the host must not wait for us.
  useEffect(() => () => onUnsavedChange?.(false), [onUnsavedChange])
  // A saved discount the price has fallen below is marked, not held: the server caps it and
  // nothing of the user's waits (KAN-1328).
  const held = manualBasePriceInvalid !== null || (discountValueInvalid !== null && (discountValueUnsaved || typeWaits))
  useEffect(() => {
    onHeldChange?.(held)
  }, [held, onHeldChange])
  useEffect(() => () => onHeldChange?.(false), [onHeldChange])

  if (deal.vehicleSnapshotFrozenAt == null && deal.vehicleSource !== 'manual') {
    return (
      <Text size="sm" c="dimmed">
        {canWrite ? t('offerWorkspace.pricing.emptyHint') : t('common.notSet')}
      </Text>
    )
  }

  const savedDiscount =
    deal.discountType == null || deal.discountValue == null
      ? t('offerWorkspace.pricing.noDiscount')
      : deal.discountType === 'percent'
        ? `${formatNumber(Number(deal.discountValue))} %`
        : formatCurrencyChf(Number(deal.discountValue))

  return (
    <Stack gap="xs">
      {deal.vehicleSource === 'manual' && canWrite ? (
        <ChfInput
          label={t('offerWorkspace.pricing.manualBasePrice')}
          disabled={disabled}
          hideControls={disabled}
          value={manualBasePrice}
          error={numberFieldError(t, manualBasePriceInvalid)}
          onChange={setManualBasePrice}
          onBlur={onManualBasePriceBlur}
        />
      ) : (
        row(t(deal.vehicleSource === 'manual' ? 'offerWorkspace.pricing.manualBasePrice' : 'offerWorkspace.pricing.basePrice'), deal.basePrice != null ? formatCurrencyChf(Number(deal.basePrice)) : '—')
      )}
      {deal.optionsTotal != null && Number(deal.optionsTotal) > 0 &&
        row(t('offerWorkspace.pricing.optionsTotal'), formatCurrencyChf(Number(deal.optionsTotal)))}
      {row(t('offerWorkspace.pricing.listPrice'), deal.listPrice != null ? formatCurrencyChf(Number(deal.listPrice)) : '—', { bold: true })}
      {deal.accessoriesTotal != null && Number(deal.accessoriesTotal) > 0 &&
        row(t('offerWorkspace.pricing.accessoriesTotal'), formatCurrencyChf(Number(deal.accessoriesTotal)))}

      {!canWrite && row(t('offerWorkspace.pricing.discountScope'), savedDiscount)}
      {canWrite && <Stack gap={4} role="group" aria-labelledby={discountHeading}>
        {/* KAN-1328: what the discount is taken off, said where it is entered. */}
        <Text id={discountHeading} size="sm" fw={600}>
          {t('offerWorkspace.pricing.discountScope')}
        </Text>
        <Group grow align="flex-start">
          <Select
            label={t('offerWorkspace.pricing.discountType')}
            disabled={disabled}
            data={[
              { value: '', label: t('offerWorkspace.pricing.noDiscount') },
              { value: 'percent', label: t('offerWorkspace.pricing.discountPercent') },
              { value: 'amount', label: t('offerWorkspace.pricing.discountAmount') },
            ]}
            value={discountType}
            onChange={(v) => pickType(v ?? '')}
          />
          {/* KAN-168: an amount discount is CHF and reads like every CHF
              amount; a percentage is not, so it stays a plain number. */}
          {discountType === 'amount' ? (
            <ChfInput
              label={t('offerWorkspace.pricing.discountValue')}
              disabled={disabled}
              hideControls={disabled}
              value={discountValue}
              error={discountError}
              onChange={setDiscountValue}
              onBlur={onDiscountValueBlur}
            />
          ) : (
            <NumberInput
              label={t('offerWorkspace.pricing.discountValue')}
              disabled={disabled || !discountType}
              hideControls={disabled}
              suffix={discountType === 'percent' ? ' %' : undefined}
              value={discountValue}
              error={discountError}
              onChange={setDiscountValue}
              onBlur={onDiscountValueBlur}
            />
          )}
        </Group>
      </Stack>}
      {deal.discountAmount != null &&
        Number(deal.discountAmount) > 0 &&
        row(t('offerWorkspace.pricing.discount'), `− ${formatCurrencyChf(Number(deal.discountAmount))}`, { negative: true })}

      {row(t('offerWorkspace.pricing.grossPrice'), deal.grossPrice != null ? formatCurrencyChf(Number(deal.grossPrice)) : '—', { bold: true })}

      <NegativeMarginNotice deal={deal} />

      {/* KAN-948 (UI/UX Specification § Progressive disclosure): cost and
          margin sit behind the kit's disclosure, closed on every load — a
          deliberate look, never open by default. Its toggle only shows, so
          the host keeps it live on a read-only deal (outside any disabled
          fieldset). */}
      {deal.margin != null && (
        <ProgressiveDisclosure label={t('offerWorkspace.pricing.internalOnly')}>
          {row(t('offerWorkspace.pricing.costBasis'), deal.costBasis != null ? formatCurrencyChf(Number(deal.costBasis)) : '—')}
          {row(t('offerWorkspace.pricing.margin'), formatCurrencyChf(Number(deal.margin)), { bold: true })}
        </ProgressiveDisclosure>
      )}
    </Stack>
  )
}
