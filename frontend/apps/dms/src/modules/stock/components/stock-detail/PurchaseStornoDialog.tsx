import { useEffect, useId, useState } from 'react'
import { Button, Checkbox, Group, Modal, Stack, Text, Textarea } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import { useFieldHint } from '../../../../shared/useFieldHint'
import { useIdempotencyKey } from '../../../../shared/useIdempotencyKey'
import type { PurchaseStornoRead, StockItemRead } from '../../../../api/types'
import { apiRefusalText } from '../../../../shared/apiRefusal'
import { isTradeInStockItem } from './tradeIn'

interface PurchaseStornoDialogProps {
  opened: boolean
  onClose: () => void
  item: Pick<StockItemRead, 'id' | 'version' | 'stockNumber' | 'pipelineRef'>
  onStornoed: (updated: StockItemRead) => void
}

/**
 * KAN-146 (PRD-Stock FR-I-05; Anto, 2026-11-05) — the only place the SPA
 * calls `POST /v1/inventory/stock-items/{id}/purchase/storno`. The purchasing
 * admin reverses a booked purchase with a stated reason (the API refuses a
 * blank one; checked here first so the user is told before the round trip).
 * The car returns to pipeline with its VIN; a reservation stays; Sales then
 * derives «nicht fakturierbar» for its contract until it is bought again. A
 * refusal (left stock, invoice requested, a stale version) is said in the UI
 * language.
 *
 * KAN-572 (Anto, 2026-11-07, option C): on a trade-in's car — a pipeline item
 * a contract's confirmation created for its trade-in (`pipelineRef`
 * `contract:<id>:trade_in`) — the user says whether the car went back to the
 * contact who traded it in (`returnedToContact`). Ticked, the contact is
 * their owner and keeper again; unticked (the default), their history stays
 * as the purchase wrote it. Any other car is never asked (the API refuses it,
 * 422 `storno_return_not_trade_in`).
 *
 * KAN-1264 (Anto, 2026-12-22, option 1; ADR-380 (6), replacing KAN-766's
 * withdrawal): a car not bought may be listed, so the storno leaves every
 * listing as it is; the answer names where the car stays listed (`listedOn`)
 * and a pop-up says so. Listed nowhere, nothing more is said.
 */

// Brand names, the same in every language (ChannelPublishCard's own list).
const MARKETPLACE_NAMES: Record<string, string> = {
  autoscout24: 'AutoScout24',
}
const WEBSITE_CHANNEL = 'website'

export function PurchaseStornoDialog({ opened, onClose, item, onStornoed }: PurchaseStornoDialogProps) {
  const { t } = useTranslation()
  const [reason, setReason] = useState('')
  const [reasonError, setReasonError] = useState<string | null>(null)
  const [returnedToContact, setReturnedToContact] = useState(false)
  const tradeIn = isTradeInStockItem(item)
  const hint = useFieldHint()
  const returnedHintId = useId()
  const [submitError, setSubmitError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [listedOn, setListedOn] = useState<string[] | null>(null)
  // KAN-266: a retried submit replays the first answer instead of a 409.
  const idempotency = useIdempotencyKey()

  useEffect(() => {
    if (opened) {
      setReason('')
      setReasonError(null)
      setReturnedToContact(false)
      setSubmitError(null)
      setListedOn(null)
      idempotency.renew()
    }
  }, [opened, idempotency])

  const submit = async () => {
    if (reason.trim().length === 0) {
      setReasonError(t('stockDetail.purchase.storno.reasonRequired'))
      return
    }
    setSubmitting(true)
    setSubmitError(null)
    try {
      const path = `/inventory/stock-items/${item.id}/purchase/storno`
      const updated = await api.post<PurchaseStornoRead>(
        path,
        tradeIn ? { reason: reason.trim(), returnedToContact } : { reason: reason.trim() },
        { 'If-Match': String(item.version), ...idempotency.headers([path]) },
      )
      idempotency.renew()
      onStornoed(updated)
      onClose()
      if (updated.listedOn.length > 0) setListedOn(updated.listedOn)
    } catch (err) {
      setSubmitError(apiRefusalText(t, err, 'stockDetail.purchase.storno.failed'))
    } finally {
      setSubmitting(false)
    }
  }

  const channelNames = (listedOn ?? [])
    .map((channel) =>
      channel === WEBSITE_CHANNEL
        ? t('stockDetail.purchase.storno.stillListedWebsite')
        : (MARKETPLACE_NAMES[channel] ?? channel),
    )
    .join(', ')

  return (
    <>
      <FormDialog
        opened={opened}
        onClose={onClose}
        title={t('stockDetail.purchase.storno.title')}
        onSubmit={submit}
        submitLabel={t('stockDetail.purchase.storno.submit')}
        cancelLabel={t('stockDetail.purchase.storno.cancel')}
        submitting={submitting}
      >
        <Stack gap="sm">
          <Text size="sm">
            {t('stockDetail.purchase.storno.body', {
              stockNumber: item.stockNumber,
            })}
          </Text>
          <Textarea
            label={t('stockDetail.purchase.storno.reasonLabel')}
            value={reason}
            onChange={(e) => {
              setReason(e.currentTarget.value)
              if (reasonError) setReasonError(null)
            }}
            error={reasonError}
            maxLength={500}
            autosize
            minRows={2}
            maxRows={5}
            withAsterisk
            data-autofocus
          />
          {tradeIn && (
            <Checkbox
              {...hint(
                t('stockDetail.purchase.storno.returnedToContact'),
                t('stockDetail.purchase.storno.returnedToContactHint'),
                { descriptionId: returnedHintId },
              )}
              checked={returnedToContact}
              onChange={(e) => setReturnedToContact(e.currentTarget.checked)}
            />
          )}
          {submitError && (
            <Text size="xs" c="red" role="alert">
              {submitError}
            </Text>
          )}
        </Stack>
      </FormDialog>
      <Modal
        opened={listedOn !== null}
        onClose={() => setListedOn(null)}
        title={t('stockDetail.purchase.storno.stillListedTitle')}
      >
        <Stack gap="md">
          <Text size="sm">
            {t('stockDetail.purchase.storno.stillListedBody', {
              channels: channelNames,
            })}
          </Text>
          <Group justify="flex-end">
            <Button onClick={() => setListedOn(null)} data-autofocus>
              {t('stockDetail.purchase.storno.stillListedOk')}
            </Button>
          </Group>
        </Stack>
      </Modal>
    </>
  )
}
