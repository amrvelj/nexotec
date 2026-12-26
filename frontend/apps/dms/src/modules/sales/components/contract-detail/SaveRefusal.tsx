import { Alert } from '@mantine/core'
import { useTranslation } from 'react-i18next'

/** Why a save in the region «Übergabe» was refused, beside what was being saved. */
export function SaveRefusal({ text, onDismiss }: { text: string | null; onDismiss: () => void }) {
  const { t } = useTranslation()
  if (!text) return null
  return (
    <Alert color="red" role="alert" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={onDismiss}>
      {text}
    </Alert>
  )
}
