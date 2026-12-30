import { Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import { RefusalAlert } from './RefusalAlert'
import { useSave } from './useSave'

/** Confirms a destructive step — deleting a list entry, deactivating a resource. */
export function ConfirmDialog({
  title,
  body,
  actionLabel,
  onClose,
  onConfirm,
  onReload,
  fallbackKey,
}: {
  title: string
  body: string
  actionLabel: string
  onClose: () => void
  onConfirm: () => Promise<void>
  onReload: () => void
  /** The text of a refusal that names no reason. */
  fallbackKey: string
}) {
  const { t } = useTranslation()
  const { refusal, reloadLabel, submitting, submit } = useSave(fallbackKey)
  return (
    <FormDialog
      opened
      destructive
      onClose={onClose}
      title={title}
      submitLabel={actionLabel}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      onSubmit={() => submit(onConfirm)}
    >
      <Stack gap="sm">
        <RefusalAlert refusal={refusal} reloadLabel={reloadLabel} onReload={onReload} />
        <Text fz="sm">{body}</Text>
      </Stack>
    </FormDialog>
  )
}
