import { useState } from 'react'
import { TextInput } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import { useMissingFields } from '../../../../shared/useMissingFields'

/**
 * KAN-1330 — «Foto hinzufügen» asks for the picture's address in a dialog of the app instead of
 * the browser's own box. The tab says a refusal above the gallery (KAN-272); the address typed is
 * offered again then, and sent unchanged it is the same request. «Abbrechen» drops it.
 */
export function AddPhotoUrlDialog({
  opened,
  onClose,
  onAdd,
}: {
  opened: boolean
  onClose: () => void
  /** Sends the photo and answers whether it was added; never rejects. */
  onAdd: (url: string) => Promise<boolean>
}) {
  const { t } = useTranslation()
  const [url, setUrl] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const missing = useMissingFields({ url: url.trim() ? undefined : t('stockDetail.publishing.media.addDialog.urlRequired') })

  const send = async () => {
    if (!missing.guard()) return
    setSubmitting(true)
    const added = await onAdd(url.trim())
    setSubmitting(false)
    missing.reset()
    if (added) setUrl('')
    onClose()
  }

  return (
    <FormDialog
      opened={opened}
      onClose={() => {
        // Escape while the request is on its way closes the dialog, but the address may be needed again.
        if (!submitting) {
          setUrl('')
          missing.reset()
        }
        onClose()
      }}
      title={t('stockDetail.publishing.media.addPhoto')}
      submitLabel={t('stockDetail.publishing.media.addDialog.submit')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      onSubmit={send}
    >
      <TextInput
        label={t('stockDetail.publishing.media.addDialog.url')}
        required
        inputMode="url"
        value={url}
        onChange={(event) => setUrl(event.currentTarget.value)}
        error={missing.error('url')}
        data-autofocus
      />
    </FormDialog>
  )
}
