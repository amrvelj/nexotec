import { useState } from 'react'
import { Alert, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { FormDialog } from '@nexotec/ui-kit'
import { useAuth } from '../auth/AuthContext'
import { resetAllGridLayouts } from '../shared/grid/useGridPreferences'

/**
 * KAN-946 — UI/UX Specification, «Global reset»: the user menu's «Alle
 * Grid-Layouts zurücksetzen» deletes every grid's stored layout and sort, and
 * needs a confirmation dialog. It says what goes and what stays (saved views),
 * and its button names the verb (§ Feedback). Every open grid shows its module
 * default at once; nothing is reloaded.
 */
export function ResetGridLayoutsDialog({ opened, onClose }: { opened: boolean; onClose: () => void }) {
  const { t } = useTranslation()
  const { user } = useAuth()
  const [submitting, setSubmitting] = useState(false)
  const [failed, setFailed] = useState(false)

  const close = () => {
    setFailed(false)
    onClose()
  }

  const confirm = async () => {
    if (!user) return
    setSubmitting(true)
    setFailed(false)
    try {
      await resetAllGridLayouts(user.id)
      close()
    } catch {
      setFailed(true)
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <FormDialog
      opened={opened}
      destructive
      onClose={close}
      title={t('shell.resetGridLayouts.title')}
      submitLabel={t('shell.resetGridLayouts.confirm')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      onSubmit={() => void confirm()}
    >
      {failed && (
        <Alert color="red" role="alert" mb="sm">
          {t('shell.resetGridLayouts.failed')}
        </Alert>
      )}
      <Text size="sm">{t('shell.resetGridLayouts.body')}</Text>
    </FormDialog>
  )
}
