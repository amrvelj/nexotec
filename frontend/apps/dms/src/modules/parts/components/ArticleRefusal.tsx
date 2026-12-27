import { Alert, Button, Stack } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { apiRefusalText, asksToReload } from '../../../shared/apiRefusal'

/**
 * A refused change of an article in one sentence, in the UI language (`apiRefusalText`). A stale
 * If-Match 409 — somebody changed the article since it was read — offers «Neu laden», which reads
 * it again; the change can then be made on what stands. A change nobody answered (KAN-1719) and a
 * failed read (`retry`) offer it too.
 */
export function ArticleRefusal({
  error,
  fallbackKey,
  onReload,
  retry = false,
}: {
  error: unknown
  fallbackKey: string
  onReload: () => void
  /** A read that failed: «Neu laden» is offered whatever the error (not only for a stale version). */
  retry?: boolean
}) {
  const { t } = useTranslation()
  return (
    <Alert color="red" role="alert">
      <Stack gap="xs" align="flex-start">
        <span>{apiRefusalText(t, error, fallbackKey)}</span>
        {(retry || asksToReload(error)) && (
          <Button size="xs" variant="default" onClick={onReload}>
            {t('parts.article.reload')}
          </Button>
        )}
      </Stack>
    </Alert>
  )
}
