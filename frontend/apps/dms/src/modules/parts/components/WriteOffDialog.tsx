import { useEffect, useState } from 'react'
import { Alert, Select, Stack, Text, TextInput } from '@mantine/core'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import type { PartsReasonRead, PartWithoutOrderRead, PartWriteOffCreate, PartWriteOffRead } from '../../../api/types'
import { useAuth } from '../../../auth/AuthContext'
import { useFieldHint } from '../../../shared/useFieldHint'
import { useMissingFields } from '../../../shared/useMissingFields'
import { apiRefusalText } from '../../../shared/apiRefusal'
import { plainQuantity } from '../partsOptions'

interface WriteOffDialogProps {
  row: PartWithoutOrderRead | null
  /** Ruling 202: the Betrieb keeps write-off reasons — one is chosen; else it is typed. */
  reasonsListed: boolean
  onClose: () => void
  onDone: (done: PartWriteOffRead) => void
}

/**
 * «Abschreiben» (KAN-1006 PR-2; section 3.6, ruling 193): how many of the row's pieces, and why.
 * The quantity starts at everything on the row; the server judges it by the article's unit and
 * what lies there, and numbers the write-off from the range «Abschreibung» (check 206).
 */
export function WriteOffDialog({ row, reasonsListed, onClose, onDone }: WriteOffDialogProps) {
  const { t } = useTranslation()
  const { activeDealership } = useAuth()
  const hint = useFieldHint()
  const dealershipId = activeDealership?.id ?? ''
  const [quantity, setQuantity] = useState('')
  const [reasonId, setReasonId] = useState<string | null>(null)
  const [reasonText, setReasonText] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<unknown>(null)

  // KAN-847: the submit says what is missing and sends nothing; it is never disabled for it.
  const missing = useMissingFields({
    quantity: quantity.trim() ? undefined : t('parts.withoutOrder.writeOff.quantityMissing'),
    reason: (reasonsListed ? reasonId !== null : reasonText.trim() !== '') ? undefined : t('parts.withoutOrder.writeOff.reasonMissing'),
  })
  const { reset } = missing

  useEffect(() => {
    if (row) {
      setQuantity(plainQuantity(row.quantity))
      setReasonId(null)
      setReasonText('')
      setError(null)
      reset()
    }
  }, [row, reset])

  const reasons = useQuery({
    queryKey: ['parts-reasons', dealershipId, 'write_off'],
    queryFn: () => api.get<{ items: PartsReasonRead[] }>(`/dealerships/${dealershipId}/parts/reasons?kind=write_off`),
    enabled: row !== null && reasonsListed && dealershipId !== '',
  })

  const submit = async () => {
    if (!row || !missing.guard()) return
    setSubmitting(true)
    setError(null)
    const body: PartWriteOffCreate = reasonsListed ? { quantity, reasonId } : { quantity, reasonText }
    try {
      onDone(await api.post<PartWriteOffRead>(`/dealerships/${dealershipId}/parts/without-order/${row.id}/write-off`, body))
    } catch (err) {
      setError(err)
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <FormDialog
      opened={row !== null}
      onClose={onClose}
      title={t('parts.withoutOrder.writeOff.title')}
      onSubmit={submit}
      submitLabel={t('parts.withoutOrder.writeOff.submit')}
      cancelLabel={t('parts.withoutOrder.writeOff.cancel')}
      submitting={submitting}
      destructive
    >
      <Stack gap="sm">
        <Text fz="sm">
          {row
            ? t('parts.withoutOrder.writeOff.intro', { article: `${row.articleNumber} ${row.articleName}`, quantity: plainQuantity(row.quantity), unit: row.unit ?? '' })
            : null}
        </Text>
        <TextInput
          label={t('parts.withoutOrder.writeOff.quantity')}
          value={quantity}
          onChange={(event) => setQuantity(event.currentTarget.value)}
          inputMode="decimal"
          error={missing.error('quantity')}
          required
          data-autofocus
        />
        {reasonsListed ? (
          <Select
            label={t('parts.withoutOrder.writeOff.reason')}
            placeholder={t('parts.withoutOrder.writeOff.reasonPick')}
            data={(reasons.data?.items ?? []).map((reason) => ({ value: reason.id, label: reason.name }))}
            value={reasonId}
            onChange={setReasonId}
            error={missing.error('reason')}
            required
          />
        ) : (
          <TextInput
            {...hint(t('parts.withoutOrder.writeOff.reasonTyped'), t('parts.withoutOrder.writeOff.reasonTypedHint'))}
            value={reasonText}
            onChange={(event) => setReasonText(event.currentTarget.value)}
            maxLength={200}
            error={missing.error('reason')}
            required
          />
        )}
        {error !== null && (
          <Alert color="red" role="alert">
            {apiRefusalText(t, error, 'parts.withoutOrder.writeOff.error')}
          </Alert>
        )}
      </Stack>
    </FormDialog>
  )
}
