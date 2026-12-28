import { useEffect } from 'react'
import { Group, Stack } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { ChfInput, EmptyFieldLabel, KeyValueRow, NumberInput, OverviewCard } from '@nexotec/ui-kit'
import { numberFieldError, useDebouncedNumberField } from '../../../../shared/useDebouncedNumberField'
import { formatCurrencyChf, formatNumber } from '../../../../shared/format'
import type { SalesPricedDealRead } from '../../../../api/types'
import { RequirementBadge } from './DealWorkspaceContainers'

interface DealLeasingContainerProps {
  deal: SalesPricedDealRead
  /** The host's autosave PATCH through its save queue; it rejects on a
   * refusal, which the host has already said (KAN-442). */
  patch: (patch: Record<string, unknown>) => Promise<void>
  /** Told whether a typed figure still waits out its debounce, so the host
   * holds «Offerte generieren» or «Vertrag bestätigen» meanwhile (KAN-344,
   * KAN-288). */
  onUnsavedChange?: (unsaved: boolean) => void
  /** Told whether a field holds a figure it will not save (KAN-1208; `PriceBuildUp`'s). */
  onHeldChange?: (held: boolean) => void
  readOnly?: boolean
  /** KAN-1649 (ADR-104): without the right to write the deal the figures are text; none, no card. */
  canWrite?: boolean
}

/**
 * Leasing — S-D03: a refused calculator, free inputs only. No hint line: the
 * decision behind it is not the seller's text (KAN-948).
 *
 * KAN-943 — one container for the offer draft and the pending contract,
 * as the other deal containers (ADR-083): the same three fields, PATCHed
 * with the same names to either host. A signed contract shows it read-only.
 */
export function DealLeasingContainer({ canWrite = true, ...props }: DealLeasingContainerProps) {
  return canWrite ? <LeasingFields {...props} /> : <LeasingFigures deal={props.deal} />
}

function LeasingFigures({ deal }: Pick<DealLeasingContainerProps, 'deal'>) {
  const { t } = useTranslation()
  const { leasingDownPayment: downPayment, leasingTermMonths: termMonths, leasingKmPerYear: kmPerYear } = deal
  if (downPayment == null && termMonths == null && kmPerYear == null) return null
  const notSet = <EmptyFieldLabel>{t('common.notSet')}</EmptyFieldLabel>
  return (
    <OverviewCard title={t('offerContainers.leasing')} badge={<RequirementBadge requirement="optional" />}>
      <KeyValueRow label={t('offerWorkspace.leasing.downPayment')}>
        {downPayment != null ? formatCurrencyChf(Number(downPayment)) : notSet}
      </KeyValueRow>
      <KeyValueRow label={t('offerWorkspace.leasing.termMonths')}>{termMonths ?? notSet}</KeyValueRow>
      <KeyValueRow label={t('offerWorkspace.leasing.kmPerYear')}>{kmPerYear != null ? formatNumber(kmPerYear) : notSet}</KeyValueRow>
    </OverviewCard>
  )
}

function LeasingFields({ deal, patch, onUnsavedChange, onHeldChange, readOnly = false }: Omit<DealLeasingContainerProps, 'canWrite'>) {
  const { t } = useTranslation()

  // KAN-8 — a NumberInput bound straight to a per-keystroke autosave PATCH
  // races itself and drops digits; the field debounces. KAN-493: never
  // negative (the API's ge=0, KAN-482).
  const [downPayment, setDownPayment, downPaymentUnsaved, downPaymentInvalid, onDownPaymentBlur] = useDebouncedNumberField(
    deal.leasingDownPayment != null ? Number(deal.leasingDownPayment) : null,
    deal.id,
    // A decimal string, never a JSON number (KAN-827).
    (value) => patch({ leasingDownPayment: value == null ? null : String(value) }),
    undefined,
    deal.version,
    true
  )
  const [termMonths, setTermMonths, termMonthsUnsaved, termMonthsInvalid, onTermMonthsBlur] = useDebouncedNumberField(
    deal.leasingTermMonths ?? null,
    deal.id,
    (value) => patch({ leasingTermMonths: value }),
    undefined,
    deal.version,
    true
  )
  const [kmPerYear, setKmPerYear, kmPerYearUnsaved, kmPerYearInvalid, onKmPerYearBlur] = useDebouncedNumberField(
    deal.leasingKmPerYear ?? null,
    deal.id,
    (value) => patch({ leasingKmPerYear: value }),
    undefined,
    deal.version,
    true
  )

  const unsaved = downPaymentUnsaved || termMonthsUnsaved || kmPerYearUnsaved
  useEffect(() => {
    onUnsavedChange?.(unsaved)
  }, [unsaved, onUnsavedChange])
  // Unmounting with nothing left to save: the host must not wait for us.
  useEffect(() => () => onUnsavedChange?.(false), [onUnsavedChange])
  const held = downPaymentInvalid !== null || termMonthsInvalid !== null || kmPerYearInvalid !== null
  useEffect(() => {
    onHeldChange?.(held)
  }, [held, onHeldChange])
  useEffect(() => () => onHeldChange?.(false), [onHeldChange])

  return (
    <OverviewCard title={t('offerContainers.leasing')} badge={<RequirementBadge requirement="optional" />}>
      <Stack gap="xs">
        <Group grow>
          <ChfInput
            label={t('offerWorkspace.leasing.downPayment')}
            disabled={readOnly}
            hideControls={readOnly}
            value={downPayment}
            error={numberFieldError(t, downPaymentInvalid)}
            onChange={setDownPayment}
            onBlur={onDownPaymentBlur}
          />
          <NumberInput
            label={t('offerWorkspace.leasing.termMonths')}
            disabled={readOnly}
            hideControls={readOnly}
            value={termMonths}
            error={numberFieldError(t, termMonthsInvalid)}
            onChange={setTermMonths}
            onBlur={onTermMonthsBlur}
          />
          <NumberInput
            label={t('offerWorkspace.leasing.kmPerYear')}
            disabled={readOnly}
            hideControls={readOnly}
            value={kmPerYear}
            error={numberFieldError(t, kmPerYearInvalid)}
            onChange={setKmPerYear}
            pasteUnits={['km']}
            onBlur={onKmPerYearBlur}
          />
        </Group>
      </Stack>
    </OverviewCard>
  )
}
