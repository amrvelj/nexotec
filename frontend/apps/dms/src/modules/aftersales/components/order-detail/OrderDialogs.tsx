import { useEffect, useId, useState, type FormEvent } from 'react'
import { Text, TextInput } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import { useOrderTurns } from '../../orderTurns'
import { RefusalAlert } from './RefusalAlert'

/** A job's name, for «Gruppe hinzufügen» and «Umbenennen». `onSave` throws on a refusal, which is shown here.
 * KAN-950 (Anto, 2026-12-25): this one field, the cursor in it, Enter submits — a form of its own. */
export function JobNameDialog({
  opened,
  title,
  submitLabel,
  initialName,
  onClose,
  onSave,
  onReload,
}: {
  opened: boolean
  title: string
  submitLabel: string
  initialName: string
  onClose: () => void
  onSave: (name: string) => Promise<void>
  onReload: () => void
}) {
  const { t } = useTranslation()
  const turns = useOrderTurns()
  const formId = useId()
  const [name, setName] = useState(initialName)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const [missing, setMissing] = useState(false)

  useEffect(() => {
    if (opened) {
      setName(initialName)
      setError(null)
      setMissing(false)
    }
  }, [opened, initialName])

  const submit = async () => {
    // A mirror of the server's `service_order_job_name_required`: said, never a held-back button.
    if (name.trim() === '') {
      setMissing(true)
      return
    }
    setSubmitting(true)
    setError(null)
    try {
      await turns.takeTurn('jobName', () => onSave(name.trim()))
    } catch (err) {
      setError(err)
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <FormDialog
      opened={opened}
      onClose={onClose}
      title={title}
      onSubmit={submit}
      submitLabel={submitLabel}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      submitDisabled={turns.pending}
      formId={formId}
    >
      <form
        id={formId}
        noValidate
        onSubmit={(e: FormEvent) => {
          e.preventDefault()
          void submit()
        }}
      >
        <TextInput
          label={t('serviceOrder.jobs.dialog.name')}
          placeholder={t('serviceOrder.jobs.dialog.namePlaceholder')}
          value={name}
          onChange={(e) => {
            setName(e.currentTarget.value)
            setMissing(false)
          }}
          error={missing ? t('serviceOrder.jobs.dialog.nameMissing') : undefined}
          maxLength={200}
          required
          data-autofocus
        />
      </form>
      {error !== null && (
        <RefusalAlert
          error={error}
          fallbackKey="serviceOrder.saveError"
          onReload={() => {
            onReload()
            onClose()
          }}
        />
      )}
    </FormDialog>
  )
}

/** «Löschen?» for a job or a position: the server decides whether it may go; a refusal is said here. */
export function ConfirmDeleteDialog({
  opened,
  title,
  body,
  onClose,
  onConfirm,
  onReload,
}: {
  opened: boolean
  title: string
  body: string
  onClose: () => void
  /** `confirmed`: sent again after «Trotzdem ändern» while somebody is clocked on the job (check 6). */
  onConfirm: (confirmed: boolean) => Promise<void>
  onReload: () => void
}) {
  const { t } = useTranslation()
  const turns = useOrderTurns()
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<unknown>(null)

  useEffect(() => {
    if (opened) setError(null)
  }, [opened])

  const submit = async (confirmed = false) => {
    setSubmitting(true)
    setError(null)
    try {
      await turns.takeTurn('delete', () => onConfirm(confirmed))
    } catch (err) {
      setError(err)
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <FormDialog
      opened={opened}
      onClose={onClose}
      title={title}
      onSubmit={() => void submit()}
      submitLabel={t('serviceOrder.positions.confirmDelete')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      submitDisabled={turns.pending}
      destructive
    >
      <Text size="sm">{body}</Text>
      {error !== null && (
        <RefusalAlert
          error={error}
          fallbackKey="serviceOrder.saveError"
          onReload={() => {
            onReload()
            onClose()
          }}
          onConfirmClocked={() => void submit(true)}
        />
      )}
    </FormDialog>
  )
}
