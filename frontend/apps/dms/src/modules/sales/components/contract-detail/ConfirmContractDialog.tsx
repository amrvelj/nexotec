import { useEffect, useState } from 'react'
import { Stack, Text, TextInput } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { formatDateOnly } from '../../../../utils/format'

/** What «Vertrag bestätigen» sends (`POST /sales/contracts/{id}/confirm`): the agreed
 * delivery day when one is entered, else nothing. */
export interface ConfirmContractBody {
  deliveryDate?: string
}

/** Today as a date-only value (`YYYY-MM-DD`) in the user's own clock. */
function todayDateOnly(now: Date = new Date()): string {
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`
}

/**
 * KAN-1563 (Anto, 24.12.2026, A) — «Vertrag bestätigen» asks once and says what it does
 * (PRD Sales FR-S-11: «signed and ready?»): the contract counts as signed, is frozen and the
 * car is reserved. It is signed today — shown, never editable (the day of a signature on
 * paper is written on the paper's «Ort, Datum» line). The agreed delivery day is optional
 * and fills the contract's «Übergabe».
 */
export function ConfirmContractDialog({
  opened,
  onClose,
  onConfirm,
}: {
  opened: boolean
  onClose: () => void
  /** Sends the confirmation; the page says a refusal itself. */
  onConfirm: (body: ConfirmContractBody | undefined) => Promise<void>
}) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const [deliveryDate, setDeliveryDate] = useState('')
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    if (opened) setDeliveryDate('')
  }, [opened])

  const send = async () => {
    setSubmitting(true)
    try {
      await onConfirm(deliveryDate ? { deliveryDate } : undefined)
    } finally {
      setSubmitting(false)
      onClose()
    }
  }

  return (
    <FormDialog
      opened={opened}
      onClose={onClose}
      title={t('contractDetail.confirmDialog.title')}
      submitLabel={t('contractDetail.confirmDialog.submit')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      onSubmit={send}
    >
      <Stack gap="sm">
        <Text size="sm">{t('contractDetail.confirmDialog.what')}</Text>
        <Text size="sm" data-testid="confirm-signed-on">
          {t('contractDetail.confirmDialog.signedOn', { date: formatDateOnly(todayDateOnly(), locale) })}
        </Text>
        <TextInput
          type="date"
          label={t('contractDetail.confirmDialog.deliveryDate')}
          value={deliveryDate}
          onChange={(e) => setDeliveryDate(e.currentTarget.value)}
          data-autofocus
        />
      </Stack>
    </FormDialog>
  )
}
