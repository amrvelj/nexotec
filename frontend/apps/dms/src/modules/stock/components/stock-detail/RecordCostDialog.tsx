import { useEffect, useState } from 'react'
import { Alert, Select, Stack } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { ChfInput, FormDialog } from '@nexotec/ui-kit'
import { translatedLedgerCategoryOptions } from '../../stockOptions'
import type { LedgerCategory } from '../../../../api/types'
import { figureOf, type NumberEntry } from '../../../../shared/numberEntry'
import { useIdempotencyKey } from '../../../../shared/useIdempotencyKey'
import { todayLocalIsoDate } from '../../../../shared/format'
import { apiRefusalText } from '../../../../shared/apiRefusal'
import { useMissingFields } from '../../../../shared/useMissingFields'
import { DateField } from '../../../../shared/DateField'

interface RecordCostDialogProps {
  opened: boolean
  onClose: () => void
  onSubmit: (data: { category: LedgerCategory; amount: string; occurredAt: string; sourceRef: string }) => Promise<void>
}

/**
 * WP-7 PR-6. `sourceRef` is client-generated — recordCost's own
 * idempotency key (services/ledger.py::record_cost). KAN-266: one per
 * request, not per click. A retry after a failure (a response lost on the
 * way back) resends the same `sourceRef`, so the ledger returns the entry
 * the first attempt booked; a corrected category, amount or date gets a new
 * one, so it is booked rather than answered with the first entry. Every
 * opening starts afresh.
 * Category options exclude the two automatic-only ones (verkaufserloes,
 * foerderung) — hand-booking them is refused server-side anyway, so
 * there's no reason to offer them here.
 */
export function RecordCostDialog({ opened, onClose, onSubmit }: RecordCostDialogProps) {
  const { t } = useTranslation()
  const [category, setCategory] = useState<LedgerCategory | ''>('')
  const [amountEntry, setAmount] = useState<NumberEntry>('')
  const amount = figureOf(amountEntry)
  const [occurredAt, setOccurredAt] = useState(() => todayLocalIsoDate())
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const categoryOptions = translatedLedgerCategoryOptions(t)
  const sourceRefs = useIdempotencyKey()
  // KAN-847: the submit is never held back; it says what is missing and sends nothing.
  const missing = useMissingFields({
    category: category ? undefined : t('stockDetail.wagenbuch.missing.category'),
    amount: amount === '' ? t('stockDetail.wagenbuch.missing.amount') : undefined,
  })
  const resetMissing = missing.reset
  useEffect(() => {
    if (!opened) return
    sourceRefs.renew()
    setError(null)
    resetMissing()
  }, [opened, sourceRefs, resetMissing])

  const submit = async () => {
    if (!missing.guard() || !category || amount === '') return
    setSubmitting(true)
    setError(null)
    try {
      const entry = { category, amount: String(amount), occurredAt: new Date(occurredAt).toISOString() }
      await onSubmit({ ...entry, sourceRef: sourceRefs.headers(entry)['Idempotency-Key'] })
      sourceRefs.renew()
      onClose()
      setCategory('')
      setAmount('')
    } catch (err) {
      // Shown, so the user can send it again: a retry carries the same sourceRef.
      setError(apiRefusalText(t, err, 'stockDetail.wagenbuch.error'))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <FormDialog
      opened={opened}
      onClose={onClose}
      title={t('stockDetail.wagenbuch.dialogTitle')}
      onSubmit={submit}
      submitLabel={t('stockDetail.wagenbuch.submit')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
    >
      <Stack gap="md">
        <Select
          label={t('stockDetail.wagenbuch.fields.category')}
          data={categoryOptions.map((o) => ({ value: o.value, label: o.label }))}
          value={category}
          onChange={(v) => setCategory((v as LedgerCategory) ?? '')}
          error={missing.error('category')}
          required
        />
        <ChfInput
          label={t('stockDetail.wagenbuch.fields.amount')}
          value={amountEntry}
          onChange={setAmount}
          error={missing.error('amount')}
          required
        />
        <DateField
          label={t('stockDetail.wagenbuch.fields.occurredAt')}
          value={occurredAt}
          onChange={setOccurredAt}
          required
        />
        {error && (
          <Alert color="red" role="alert">
            {error}
          </Alert>
        )}
      </Stack>
    </FormDialog>
  )
}
