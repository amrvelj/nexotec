import { useState } from 'react'
import { Alert, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'

export interface TradeInRemovalDialogProps {
  opened: boolean
  /** What the question names, kept from its opening: the deal has lost it while the dialog closes. */
  vehicle: string
  /** The trade-in's figure comes from a valuation, which stays. */
  valued: boolean
  onClose: () => void
  onRemove: () => Promise<void>
  /** What a refused removal says. */
  refusalText: (err: unknown) => string
}

/** KAN-1331 — «Eintauschfahrzeug entfernen» asks first (ADR-401). A refusal is said in the dialog. */
export function TradeInRemovalDialog({ opened, vehicle, valued, onClose, onRemove, refusalText }: TradeInRemovalDialogProps) {
  const { t } = useTranslation()
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const close = () => {
    setError(null)
    onClose()
  }

  const remove = async () => {
    setSubmitting(true)
    setError(null)
    try {
      await onRemove()
      close()
    } catch (err) {
      setError(refusalText(err))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <FormDialog
      opened={opened}
      onClose={close}
      title={t('offerWorkspace.tradeIn.remove')}
      onSubmit={remove}
      submitLabel={t('common.remove')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      destructive
    >
      <Text size="sm">{t('offerWorkspace.tradeIn.removeQuestion', { vehicle })}</Text>
      {valued && <Text size="sm">{t('offerWorkspace.tradeIn.removeKeepsValuation')}</Text>}
      {error && <Alert color="red" py="xs">{error}</Alert>}
    </FormDialog>
  )
}
