import { useEffect, useState } from 'react'
import { Button, Group, Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import { api, ApiError } from '../../../../api/client'
import type { StockItemRead } from '../../../../api/types'
import { apiRefusalText, isStaleVersion } from '../../../../shared/apiRefusal'

export interface DeleteStockItemDialogProps {
  opened: boolean
  onClose: () => void
  item: Pick<StockItemRead, 'id' | 'version' | 'stockNumber' | 'vehicleLabel'>
  /** The car is gone: the host leaves its page. */
  onDeleted: () => void
  /** Re-reads the car after a stale If-Match. */
  onReload: () => void
}

/**
 * KAN-926 (PRD-Stock FR-I-04; Anto, 2026-12-11: «Delete anyway; the open offers and pending contracts
 * get the flag») — «Löschen» of a pipeline car never bought, asked once: which car, that it does not
 * come back, and that its open offers and contracts stay and say so. The only place the SPA calls
 * `DELETE /v1/inventory/stock-items/{id}`. A refusal is said in the UI language; a car changed
 * meanwhile offers «Neu laden». A 404 means the car is gone already (a second click, another user):
 * that is what was asked for, so it counts as done.
 */
export function DeleteStockItemDialog({ opened, onClose, item, onDeleted, onReload }: DeleteStockItemDialogProps) {
  const { t } = useTranslation()
  const [refusal, setRefusal] = useState<{ text: string; stale: boolean } | null>(null)
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    if (opened) setRefusal(null)
  }, [opened])

  const submit = async () => {
    setSubmitting(true)
    setRefusal(null)
    try {
      await api.delete(`/inventory/stock-items/${item.id}`, { 'If-Match': String(item.version) })
    } catch (err) {
      if (!(err instanceof ApiError && err.status === 404)) {
        setRefusal({ text: apiRefusalText(t, err, 'stockDetail.delete.failed'), stale: isStaleVersion(err) })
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
