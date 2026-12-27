import { useEffect, useState } from 'react'
import { Select, Stack, Text, Textarea } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import { useIdempotencyKey } from '../../../../shared/useIdempotencyKey'
import type { StockItemCondition, StockItemRead } from '../../../../api/types'
import { translatedStockConditionLabel } from '../../stockOptions'
import { apiRefusalText } from '../../../../shared/apiRefusal'
import { useMissingFields } from '../../../../shared/useMissingFields'

interface ChangeConditionDialogProps {
  opened: boolean
  onClose: () => void
  item: Pick<StockItemRead, 'id' | 'version' | 'stockNumber' | 'condition' | 'conditionChangeTargets'>
  onChanged: (updated: StockItemRead) => void
}

/**
 * KAN-571 (Anto, 2026-11-07, 2b option A) — «Zustand ändern»: the only place
 * the SPA calls `POST /v1/inventory/stock-items/{id}/condition`
 * (`stock_condition`, If-Match, an Idempotency-Key per opening).
 *
 * KAN-926 (PRD-Stock FR-I-21, K-11): the dialog offers only the conditions
 * the car may change to — the read's `conditionChangeTargets` (new → demo,
 * new → tagesz, demo ↔ tagesz) — and asks for the reason the server requires
 * and audits. Nothing is preselected; an unchosen condition or an empty
 * reason is said beside its field on submit (KAN-847: the submit is never
 * held back). A refusal (a stale version among them) is said in the UI language.
 */
export function ChangeConditionDialog({ opened, onClose, item, onChanged }: ChangeConditionDialogProps) {
  const { t } = useTranslation()
  const [condition, setCondition] = useState<StockItemCondition | null>(null)
  const [reason, setReason] = useState('')
  const [submitError, setSubmitError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  // KAN-266: a retried submit replays the first answer instead of a 409.
  const idempotency = useIdempotencyKey()
  const targets = item.conditionChangeTargets
  const missing = useMissingFields({
    condition: condition === null ? t('stockDetail.condition.chooseTarget') : undefined,
    reason: reason.trim() === '' ? t('stockDetail.condition.reasonRequired') : undefined,
  })
  const resetMissing = missing.reset

  useEffect(() => {
    if (opened) {
      setCondition(null)
      setReason('')
      setSubmitError(null)
      idempotency.renew()
      resetMissing()
    }
  }, [opened, item.condition, idempotency, resetMissing])

  const submit = async () => {
    if (!missing.guard() || condition === null) return
    setSubmitting(true)
    setSubmitError(null)
    try {
      const path = `/inventory/stock-items/${item.id}/condition`
      const body = { condition, reason: reason.trim() }
      const updated = await api.post<StockItemRead>(path, body, {
        'If-Match': String(item.version),
        ...idempotency.headers([path, body]),
      })
      idempotency.renew()
      onChanged(updated)
      onClose()
    } catch (err) {
      setSubmitError(apiRefusalText(t, err, 'stockDetail.condition.failed'))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <FormDialog
      opened={opened}
      onClose={onClose}
      title={t('stockDetail.condition.title')}
      onSubmit={submit}
      submitLabel={t('stockDetail.condition.submit')}
      cancelLabel={t('stockDetail.condition.cancel')}
      submitting={submitting}
    >
      <Stack gap="sm">
        <Text size="sm">
          {t('stockDetail.condition.current', {
            stockNumber: item.stockNumber,
            condition: translatedStockConditionLabel(t, item.condition),
          })}
        </Text>
        <Select
          label={t('stockDetail.condition.label')}
          data={targets.map((value) => ({ value, label: translatedStockConditionLabel(t, value) }))}
          value={condition}
          onChange={(value) => setCondition(value as StockItemCondition | null)}
          allowDeselect={false}
          withAsterisk
          error={missing.error('condition')}
          data-autofocus
        />
        <Textarea
          label={t('stockDetail.condition.reasonLabel')}
          value={reason}
          onChange={(event) => setReason(event.currentTarget.value)}
          withAsterisk
          autosize
          minRows={2}
          maxLength={500}
          error={missing.error('reason')}
        />
        {submitError && (
          <Text size="xs" c="red" role="alert">
            {submitError}
          </Text>
        )}
      </Stack>
    </FormDialog>
  )
}
