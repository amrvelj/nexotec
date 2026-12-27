import { useEffect, useRef, useState } from 'react'
import { Alert, Button, Group, Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { TriangleAlert } from 'lucide-react'
import { FormDialog } from '@nexotec/ui-kit'
import { api, ApiError } from '../../../../api/client'
import type { StockItemRead } from '../../../../api/types'
import { apiRefusalText, asksToReload } from '../../../../shared/apiRefusal'
import { formatCurrencyChf } from '../../../../shared/format'

export interface DeleteStockItemDialogProps {
  opened: boolean
  onClose: () => void
  item: Pick<StockItemRead, 'id' | 'version' | 'stockNumber' | 'vehicleLabel' | 'bookedOnDelete'>
  /** The car is gone: the host leaves its page. */
  onDeleted: () => void
  /** Re-reads the car after a stale If-Match, or an amount booked since. */
  onReload: () => void
}

/**
 * KAN-926 (PRD-Stock FR-I-04; Anto, 2026-12-11: «Delete anyway; the open offers and pending contracts
 * get the flag») — «Löschen» of a pipeline car never bought, asked once: which car, that it does not
 * come back, and that its open offers and contracts stay and say so. The only place the SPA calls
 * `DELETE /v1/inventory/stock-items/{id}`. A refusal is said in the UI language; a car changed
 * meanwhile offers «Neu laden». A 404 means the car is gone already (a second click, another user):
 * that is what was asked for, so it counts as done.
 *
 * KAN-1727 (Anto, 2026-12-27, option B): amounts booked on the car are named before the click, and the
 * number of entries named goes with the DELETE, which refuses any other number: one booked while the
 * dialog was open is never deleted unseen («Neu laden» shows it). A role without prices cannot be told
 * the amounts, so it cannot delete such a car: its click sends nothing and leads to the reason (KAN-847).
 */
export function DeleteStockItemDialog({ opened, onClose, item, onDeleted, onReload }: DeleteStockItemDialogProps) {
  const { t } = useTranslation()
  const booked = item.bookedOnDelete ?? null
  // Null for a reader «ohne Preise» (KAN-872): there is an amount, and this dialog cannot name it.
  const amounts = booked?.costs != null && booked.revenues != null ? { costs: booked.costs, revenues: booked.revenues } : null
  const amountsHidden = booked !== null && amounts === null
  const [refusal, setRefusal] = useState<{ text: string; stale: boolean } | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const bookedAlert = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (opened) setRefusal(null)
  }, [opened])

  const submit = async () => {
    if (amountsHidden) {
      bookedAlert.current?.focus()
      return
    }
    setSubmitting(true)
    setRefusal(null)
    try {
      const named = booked ? `?bookedEntries=${booked.entryCount}` : ''
      await api.delete(`/inventory/stock-items/${item.id}${named}`, { 'If-Match': String(item.version) })
    } catch (err) {
      if (!(err instanceof ApiError && err.status === 404)) {
        setRefusal({
          text: apiRefusalText(t, err, 'stockDetail.delete.failed'),
          stale: asksToReload(err) || (err instanceof ApiError && err.details?.reason === 'stock_item_delete_ledger'),
        })
        setSubmitting(false)
        return
      }
    }
    setSubmitting(false)
    onClose()
    onDeleted()
  }

  return (
    <FormDialog
      opened={opened}
      onClose={onClose}
      destructive
      title={t('stockDetail.delete.title', { stockNumber: item.stockNumber })}
      onSubmit={submit}
      submitLabel={t('stockDetail.delete.action')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
    >
      <Stack gap="sm">
        <Text size="sm">{t('stockDetail.delete.body', { vehicle: item.vehicleLabel })}</Text>
        <Text size="sm">{t('stockDetail.delete.dealsStay')}</Text>
        {booked && (
          <Alert ref={bookedAlert} tabIndex={-1} color={amountsHidden ? 'red' : 'yellow'} icon={<TriangleAlert size={16} aria-hidden />}>
            <Text size="sm">
              {amounts
                ? t('stockDetail.delete.booked', {
                    count: booked.entryCount,
                    costs: formatCurrencyChf(amounts.costs),
                    revenues: formatCurrencyChf(amounts.revenues),
                  })
                : t('stockDetail.delete.bookedHidden')}
            </Text>
            {amounts && <Text size="sm">{t('stockDetail.delete.bookedStays')}</Text>}
          </Alert>
        )}
        {refusal && (
          <Group gap="xs" role="alert">
            <Text size="sm" c="red">
              {refusal.text}
            </Text>
            {refusal.stale && (
              <Button
                size="xs"
                variant="default"
                onClick={() => {
                  onReload()
                  setRefusal(null)
                }}
              >
                {t('common.inlineEdit.reload')}
              </Button>
            )}
          </Group>
        )}
      </Stack>
    </FormDialog>
  )
}
