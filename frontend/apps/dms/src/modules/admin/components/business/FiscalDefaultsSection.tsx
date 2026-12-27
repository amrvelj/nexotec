import { useCallback, useState } from 'react'
import { useFieldHint } from '../../../../shared/useFieldHint'
import { figureOf } from '../../../../shared/numberEntry'
import { useMissingFields } from '../../../../shared/useMissingFields'
import { useOptionalNumberEntry } from '../../../../shared/useOptionalNumberEntry'
import { Select, SimpleGrid, Stack, Text, TextInput } from '@mantine/core'
import { NumberInput } from '@nexotec/ui-kit'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Calculator } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { api } from '../../../../api/client'
import type { ChartOfAccountsVariant, DealershipRead, DealershipSettingsRead, DealershipSettingsUpdate, PeriodLockPolicy } from '../../../../api/types'
import { CASH_ROUNDINGS, CHART_VARIANTS, DAY_OPTIONS, MONTHS, PERIOD_LOCK_POLICIES, businessRefusalText, joinFiscalYearStart, orNull, splitFiscalYearStart } from '../../businessOptions'
import { settingsKey } from '../../../../shared/dealershipQueryKeys'
import { useAdministeredDealership } from '../../../../shared/useAdministeredDealership'
import { SectionCard } from './SectionCard'
import { StaffReasonField } from './StaffReasonField'
import { useDealershipPatch } from './useDealershipPatch'
import { useRecordForm } from './useRecordForm'

interface Form {
  currency: string
  cashRounding: string
  defaultPaymentTermsDays: number | string
  fiscalMonth: string
  fiscalDay: string
  accountingSystem: string
  mandant: string
  chartOfAccountsVariant: ChartOfAccountsVariant
  periodLockPolicy: PeriodLockPolicy
}

/**
 * Firmendaten › Commercial and fiscal defaults (KAN-203, FR-A-25): what every
 * document and module inherits. Every value ships with a neutral default,
 * so the form is never empty. The VAT rate is the dealership's own column
 * (ADR-057's one figure), edited here because this is the one
 * administration surface (A-RULE-0) — its meaning is untouched; it has its
 * own loaded record and If-Match. A Nexotec employee in an active Betrieb
 * states one reason for the save, kept with each record (KAN-914, D-A-53).
 */
export function FiscalDefaultsSection({ dealership, settings }: { dealership: DealershipRead; settings: DealershipSettingsRead }) {
  const { t } = useTranslation()
  const hint = useFieldHint()
  const queryClient = useQueryClient()
  const toForm = useCallback(
    (s: DealershipSettingsRead): Form => {
      const { month, day } = splitFiscalYearStart(s.fiscalYearStart)
      return {
        currency: s.currency,
        cashRounding: String(s.cashRounding),
        defaultPaymentTermsDays: s.defaultPaymentTermsDays,
        fiscalMonth: month,
        fiscalDay: day,
        accountingSystem: s.accountingSystem ?? '',
        mandant: s.mandant ?? '',
        chartOfAccountsVariant: s.chartOfAccountsVariant,
        periodLockPolicy: s.periodLockPolicy,
      }
    },
    [],
  )
  const { form, set, dirty, markSaved, loaded } = useRecordForm(settings, toForm)
  // The dealership record the VAT rate was loaded from (its version is that PATCH's If-Match).
  const vat = useRecordForm(dealership, useCallback((d: DealershipRead): { vatRate: number | string } => ({ vatRate: d.vatRate ?? '' }), []))
  const paymentTermsInput = useOptionalNumberEntry(form.defaultPaymentTermsDays, (v) => set('defaultPaymentTermsDays', v), { whole: true })
  const vatRateInput = useOptionalNumberEntry(vat.form.vatRate, (v) => vat.set('vatRate', v))
  const [error, setError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)
  const dealershipPatch = useDealershipPatch(dealership.id)
  const { needsReason } = useAdministeredDealership()
  const [reason, setReason] = useState('')

  // KAN-1713 (Anto, 27.12.2026): emptied, it is refused; payable at once is a typed 0, never an empty field's.
  const paymentTermsDays = figureOf(form.defaultPaymentTermsDays)
  const paymentTermsMissing = paymentTermsDays === ''
  const missing = useMissingFields({ paymentTerms: paymentTermsMissing ? t('business.fiscal.paymentTermsMissing') : undefined })

  const settingsChanges = (): DealershipSettingsUpdate => {
    const c: DealershipSettingsUpdate = {}
    if (form.currency.trim().toUpperCase() !== loaded.currency) c.currency = form.currency.trim().toUpperCase()
    if (form.cashRounding !== String(loaded.cashRounding)) c.cashRounding = form.cashRounding
    if (paymentTermsDays !== '' && paymentTermsDays !== loaded.defaultPaymentTermsDays) c.defaultPaymentTermsDays = paymentTermsDays
    const fiscal = joinFiscalYearStart(form.fiscalMonth, form.fiscalDay)
    if (fiscal !== loaded.fiscalYearStart) c.fiscalYearStart = fiscal
    if (orNull(form.accountingSystem) !== (loaded.accountingSystem ?? null)) c.accountingSystem = orNull(form.accountingSystem)
    if (orNull(form.mandant) !== (loaded.mandant ?? null)) c.mandant = orNull(form.mandant)
    if (form.chartOfAccountsVariant !== loaded.chartOfAccountsVariant) c.chartOfAccountsVariant = form.chartOfAccountsVariant
    if (form.periodLockPolicy !== loaded.periodLockPolicy) c.periodLockPolicy = form.periodLockPolicy
    return c
  }
  const vatRateChanged = String(vat.form.vatRate) !== String(vat.loaded.vatRate ?? '')
  const hasChanges = (dirty || vat.dirty) && (paymentTermsMissing || Object.keys(settingsChanges()).length > 0 || vatRateChanged)
  const reasonMissing = needsReason && hasChanges && reason.trim() === ''

  const save = useMutation({
    mutationFn: async () => {
      // Each record is marked saved the moment its own PATCH returns (and
      // becomes `loaded` before the cache delivers it), so a second save in
      // a row carries the right version — also when the other PATCH fails.
      const changes = settingsChanges()
      const stated = needsReason ? reason.trim() : undefined
      if (Object.keys(changes).length > 0) {
        if (stated) changes.reason = stated
        const updated = await api.patch<DealershipSettingsRead>(`/dealerships/${dealership.id}/settings`, changes, { 'If-Match': String(loaded.version) })
        markSaved(updated)
        queryClient.setQueryData(settingsKey(dealership.id), updated)
      } else {
        markSaved(loaded)
      }
      if (vatRateChanged) {
        const updated = await new Promise<DealershipRead>((resolve, reject) =>
          dealershipPatch.save(
            {
              changes: { vatRate: vat.form.vatRate === '' ? null : String(vat.form.vatRate), ...(stated ? { auditNote: stated } : {}) },
              version: vat.loaded.version,
            },
            { onSuccess: resolve, onError: reject },
          ),
        )
        vat.markSaved(updated)
      } else {
        vat.markSaved(vat.loaded)
      }
    },
    onSuccess: () => {
      setError(null)
      setSaved(true)
      setReason('')
      missing.reset()
    },
    onError: (err) => {
      setSaved(false)
      setError(businessRefusalText(t, err))
    },
  })

  return (
    <SectionCard
      title={t('business.fiscal.title')}
      icon={<Calculator size={20} />}
      onSave={() => {
        if (missing.guard()) save.mutate()
      }}
      dirty={hasChanges}
      // A missing figure is said at its field first, by the guard above; the reason's sentence stands beside «Speichern».
      saveBlocked={reasonMissing && !paymentTermsMissing}
      saveBlockedReason={reasonMissing ? t('business.staffReason.missing') : null}
      saving={save.isPending}
      error={error}
      onDismissError={() => setError(null)}
      saved={saved}
    >
      <Stack gap="md">
        <Text c="dimmed" fz="sm">
          {t('business.fiscal.hint')}
        </Text>
        <SimpleGrid cols={{ base: 1, sm: 3 }}>
          <TextInput {...hint(t('business.fiscal.currency'), t('business.fiscal.currencyHint'))} value={form.currency} onChange={(e) => set('currency', e.currentTarget.value.toUpperCase())} maxLength={3} />
          <Select label={t('business.fiscal.cashRounding')} data={CASH_ROUNDINGS.map((v) => ({ value: v, label: `${v} CHF` }))} value={form.cashRounding} onChange={(v) => v && set('cashRounding', v)} allowDeselect={false} />
          <NumberInput label={t('business.fiscal.paymentTerms')} {...paymentTermsInput.field(missing.error('paymentTerms'))} min={0} max={365} suffix={` ${t('business.fiscal.days')}`} />
          <Select label={t('business.fiscal.fiscalMonth')} data={MONTHS.map((m) => ({ value: m, label: t(`business.fiscal.months.${m}`) }))} value={form.fiscalMonth} onChange={(v) => v && set('fiscalMonth', v)} allowDeselect={false} />
          <Select label={t('business.fiscal.fiscalDay')} data={DAY_OPTIONS} value={form.fiscalDay} onChange={(v) => v && set('fiscalDay', v)} allowDeselect={false} />
          <NumberInput {...hint(t('business.fiscal.vatRate'), t('business.fiscal.vatRateHint'))} {...vatRateInput.field()} min={0} max={99.99} clampBehavior="none" decimalScale={2} suffix=" %" />
        </SimpleGrid>
        <SimpleGrid cols={{ base: 1, sm: 2 }}>
          <TextInput {...hint(t('business.fiscal.accountingSystem'), t('business.fiscal.accountingSystemHint'))} value={form.accountingSystem} onChange={(e) => set('accountingSystem', e.currentTarget.value)} placeholder="Abacus, bexio, Sage …" />
          <TextInput label={t('business.fiscal.mandant')} value={form.mandant} onChange={(e) => set('mandant', e.currentTarget.value)} />
          <Select label={t('business.fiscal.chartOfAccounts')} data={CHART_VARIANTS.map((v) => ({ value: v, label: t(`business.fiscal.charts.${v}`) }))} value={form.chartOfAccountsVariant} onChange={(v) => v && set('chartOfAccountsVariant', v as ChartOfAccountsVariant)} allowDeselect={false} />
          <Select {...hint(t('business.fiscal.periodLock'), t('business.fiscal.periodLockHint'))} data={PERIOD_LOCK_POLICIES.map((v) => ({ value: v, label: t(`business.fiscal.locks.${v}`) }))} value={form.periodLockPolicy} onChange={(v) => v && set('periodLockPolicy', v as PeriodLockPolicy)} allowDeselect={false} />
        </SimpleGrid>
        {needsReason && hasChanges && <StaffReasonField value={reason} onChange={setReason} />}
      </Stack>
    </SectionCard>
  )
}
