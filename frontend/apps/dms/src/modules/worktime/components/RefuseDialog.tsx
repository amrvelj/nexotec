import { useState } from 'react'
import { Stack, Textarea } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import { RefusalAlert } from '../../../shared/RefusalAlert'
import { useFocusRefused } from '../../../shared/useFocusRefused'
import { useMissingFields } from '../../../shared/useMissingFields'
import { useSave } from '../../../shared/useSave'

const REASON_LENGTH = 500

/** A refusal says why (FR-Z-16); the person reads it. */
export function RefuseDialog({
  title,
  onClose,
  onRefuse,
  onReload,
}: {
  title: string
  onClose: () => void
  onRefuse: (reason: string) => Promise<void>
  onReload: () => void
}) {
  const { t } = useTranslation()
  const [reason, setReason] = useState('')
  const { refusal, reloadLabel, submitting, submit } = useSave('worktime.saveError')
  const { ref, focus } = useFocusRefused()
  const missing = useMissingFields({ reason: reason.trim() === '' ? t('worktime.missing.reason') : undefined })
  return (
    <FormDialog
      opened
      destructive
      onClose={onClose}
      title={title}
      submitLabel={t('worktime.act.refuse')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      onSubmit={() => {
        if (!missing.guard()) return focus()
        return submit(() => onRefuse(reason.trim()))
      }}
    >
      <Stack gap="sm" ref={ref}>
        <RefusalAlert refusal={refusal} reloadLabel={reloadLabel} onReload={onReload} />
        <Textarea
          label={t('worktime.reason')}
          required
          autosize
          minRows={2}
          maxLength={REASON_LENGTH}
          value={reason}
          onChange={(event) => setReason(event.currentTarget.value)}
          error={missing.error('reason')}
          data-autofocus
        />
      </Stack>
    </FormDialog>
  )
}
